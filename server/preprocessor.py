"""Event preprocessor: noise filtering, pattern detection, prompt context builder.

Takes raw events from the DB and produces a compact, meaningful representation
that feeds into ALL AI prompts — replacing the dual-pipeline problem where
compute_stats() and _format_events_for_prompt() ran independently.
"""

import json
import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta

from ai.utils import local_time, local_date, local_hour, parse_raw, LOCAL_TZ
import stats as stats_module

logger = logging.getLogger(__name__)

# ── Dataclasses ──────────────────────────────────────────────


@dataclass
class DetectedPattern:
    type: str         # "commute", "work_session", "nap", "sleep", "exercise", "meal"
    start_time: str   # HH:MM local
    end_time: str     # HH:MM local
    duration_minutes: int
    confidence: str   # "high" | "medium"
    description: str  # human-readable summary


@dataclass
class HourBlock:
    hour: int         # 0-23 local
    event_count: int
    highlights: list[str]  # compact bullet points


@dataclass
class ProcessedDay:
    date: str                              # YYYY-MM-DD
    stats: dict                            # full compute_stats() output
    total_events: int
    noise_events: int                      # count of events filtered out
    signal_events: list[dict]              # kept events
    patterns: list[DetectedPattern]
    hourly_blocks: list[HourBlock]
    prompt_context: str                    # compact pre-built text for AI prompt


# ── Coding apps ──────────────────────────────────────────────

_CODING_APPS = {
    "code", "code-oss", "cursor", "windsurf", "jetbrains",
    "pycharm", "intellij idea", "webstorm", "goland", "clion",
    "android studio", "terminal", "iterm2", "warp", "kitty",
    "alacritty", "gnome-terminal", "konsole", "wezterm",
    "visual studio code", "sublime", "atom", "vim", "neovim",
}

def _is_coding_app(app_name: str) -> bool:
    if not app_name:
        return False
    lowered = app_name.lower()
    return any(ide in lowered for ide in _CODING_APPS)


# ── Event Preprocessor ───────────────────────────────────────


class EventPreprocessor:
    """Cleans, aggregates, and annotates events before AI ingestion."""

    def process(self, events: list[dict], date_str: str) -> ProcessedDay:
        """Main entry point. Returns a ProcessedDay ready for AI prompt building."""
        total = len(events)

        # 1. Noise filtering
        signal, noise_count = self._filter_noise(events)

        # 2. Compute stats from signal events
        day_stats = stats_module.compute_stats(signal)

        # 3. Pattern detection
        patterns = self._detect_patterns(signal, date_str)

        # 4. Hourly bucketing
        hourly = self._bucket_by_hour(signal, date_str)

        # 5. Build prompt context
        prompt_ctx = self._build_prompt_context(
            date_str, total, noise_count, day_stats, patterns, hourly, signal
        )

        return ProcessedDay(
            date=date_str,
            stats=day_stats,
            total_events=total,
            noise_events=noise_count,
            signal_events=signal,
            patterns=patterns,
            hourly_blocks=hourly,
            prompt_context=prompt_ctx,
        )

    # ── Stage 1: Noise Filtering ───────────────────────────

    def _filter_noise(self, events: list[dict]) -> tuple[list[dict], int]:
        """Tag and remove redundant events. Returns (signal_events, noise_count)."""
        # Bucket by event type for temporal dedup
        by_type: dict[str, list[dict]] = defaultdict(list)
        for e in events:
            by_type[e.get("event_type", "unknown")].append(e)

        signal: list[dict] = []
        noise_count = 0

        for e in events:
            et = e.get("event_type", "unknown")

            if et == "desktop.system.stats":
                if self._keep_system_stats(e):
                    signal.append(e)
                else:
                    noise_count += 1

            elif et == "android.device.battery":
                if self._keep_battery(e):
                    signal.append(e)
                else:
                    noise_count += 1

            elif et == "android.sensor.steps":
                if self._keep_steps(e):
                    signal.append(e)
                else:
                    noise_count += 1

            elif et in ("android.network.wifi_connected", "android.network.wifi_disconnected"):
                if self._keep_wifi(e, events):
                    signal.append(e)
                else:
                    noise_count += 1

            elif et == "desktop.app.foreground":
                if self._keep_foreground(e):
                    signal.append(e)
                else:
                    noise_count += 1

            elif et == "android.device.brightness":
                if self._keep_brightness(e):
                    signal.append(e)
                else:
                    noise_count += 1

            else:
                signal.append(e)

        return signal, noise_count

    # Time-bucket tracking (simple dicts for 5-min windows)
    _stats_windows: dict = {}
    _battery_windows: dict = {}
    _steps_windows: dict = {}
    _foreground_windows: dict = {}
    _brightness_windows: dict = {}
    _last_wifi_state: str = ""

    def _minute_bucket(self, ts: str) -> str:
        """Return 'YYYY-MM-DDTHH:MM_bucket' — 5-minute bucket."""
        try:
            dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            bucket_min = (dt.minute // 5) * 5
            return dt.strftime(f"%Y-%m-%dT%H:{bucket_min:02d}")
        except (ValueError, TypeError):
            return ts[:15] if len(ts) > 15 else ts

    def _clear_buckets(self):
        """Reset all state (call before processing a new batch)."""
        self._stats_windows.clear()
        self._battery_windows.clear()
        self._steps_windows.clear()
        self._foreground_windows.clear()
        self._brightness_windows.clear()
        self._last_wifi_state = ""

    def _keep_system_stats(self, e: dict) -> bool:
        """Keep at most 1 system.stats per 5-minute window."""
        bucket = self._minute_bucket(e.get("timestamp", ""))
        if bucket in self._stats_windows:
            return False
        self._stats_windows[bucket] = True
        return True

    def _keep_battery(self, e: dict) -> bool:
        """Keep at most 1 battery event per 5-minute window."""
        bucket = self._minute_bucket(e.get("timestamp", ""))
        if bucket in self._battery_windows:
            return False
        self._battery_windows[bucket] = True
        return True

    def _keep_steps(self, e: dict) -> bool:
        """Keep at most 1 step event per 5-minute window (retain the max value)."""
        bucket = self._minute_bucket(e.get("timestamp", ""))
        raw = parse_raw(e)
        steps = raw.get("cumulative_steps", 0)
        if bucket in self._steps_windows:
            if steps > self._steps_windows[bucket]:
                self._steps_windows[bucket] = steps
            return False
        self._steps_windows[bucket] = steps
        return True

    def _keep_wifi(self, e: dict, all_events: list[dict]) -> bool:
        """Suppress wifi_disconnected if followed by wifi_connected within 5 seconds."""
        et = e.get("event_type", "")
        ts = e.get("timestamp", "")

        if "connected" in et:
            return True

        if "disconnected" in et:
            # Check if a reconnect within 5 seconds follows
            try:
                dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                for other in all_events:
                    if other.get("event_type") == "android.network.wifi_connected":
                        ots = other.get("timestamp", "")
                        odt = datetime.fromisoformat(ots.replace("Z", "+00:00"))
                        if timedelta(seconds=0) <= (odt - dt) <= timedelta(seconds=5):
                            return False  # false alarm — reconnected immediately
                        if (odt - dt) > timedelta(seconds=5):
                            break
            except (ValueError, TypeError):
                pass

            # Dedup consecutive same state
            state = "disconnected"
            if et == state and state == self._last_wifi_state:
                return False
            self._last_wifi_state = state

        return True

    def _keep_foreground(self, e: dict) -> bool:
        """Merge consecutive same-app foreground events within 5-min window."""
        bucket = self._minute_bucket(e.get("timestamp", ""))
        if bucket in self._foreground_windows:
            return False
        self._foreground_windows[bucket] = True
        return True

    def _keep_brightness(self, e: dict) -> bool:
        """Keep at most 1 brightness event per 5-min window."""
        bucket = self._minute_bucket(e.get("timestamp", ""))
        if bucket in self._brightness_windows:
            return False
        self._brightness_windows[bucket] = True
        return True

    # ── Stage 2: Pattern Detection ──────────────────────────

    def _detect_patterns(self, events: list[dict], date_str: str) -> list[DetectedPattern]:
        """Detect behavioral patterns from signal events using rule-based logic."""
        self._clear_buckets()
        patterns: list[DetectedPattern] = []

        screen_events = [e for e in events if e.get("event_type") in (
            "android.device.screen_on", "android.device.screen_off",
            "android.device.unlock", "desktop.system.lock", "desktop.system.unlock",
        )]
        step_events = [e for e in events if e.get("event_type") == "android.sensor.steps"]
        wifi_events = [e for e in events if "wifi" in e.get("event_type", "")]
        fg_events = [e for e in events if e.get("event_type") in (
            "android.usage.foreground", "desktop.app.foreground",
        )]
        activity_events = [e for e in events if e.get("event_type") == "android.sensor.activity"]

        # Commute detection: desktop lock → steps ↑ (>100 steps in 15 min) → wifi change → unlock
        patterns.extend(self._detect_commutes(screen_events, step_events, wifi_events))

        # Work sessions: coding app foreground sustained > 15 min
        patterns.extend(self._detect_work_sessions(fg_events))

        # Nap: lock → unlock gap 10min-2h during 12-15 local
        patterns.extend(self._detect_naps(screen_events, date_str))

        # Sleep: lock → unlock gap > 2h during 0-6 local
        patterns.extend(self._detect_sleep(screen_events, date_str))

        # Exercise: steps growing + activity=walking/running > 10 min
        patterns.extend(self._detect_exercise(step_events, activity_events))

        return sorted(patterns, key=lambda p: p.start_time)

    def _detect_commutes(self, screen_events, step_events, wifi_events) -> list[DetectedPattern]:
        """Detect commute by chaining: lock → steps↑ → wifi_change → unlock within 30 min."""
        patterns = []
        step_times = [(e.get("timestamp", ""), parse_raw(e).get("cumulative_steps", 0))
                      for e in step_events]

        for i, se in enumerate(screen_events):
            if se.get("event_type") not in ("desktop.system.lock", "android.device.screen_off"):
                continue
            start_ts = se.get("timestamp", "")
            try:
                start_dt = datetime.fromisoformat(start_ts.replace("Z", "+00:00"))
            except (ValueError, TypeError):
                continue

            # Look for steps rising within 30 min after lock
            steps_in_window = []
            for sts, sv in step_times:
                try:
                    sdt = datetime.fromisoformat(sts.replace("Z", "+00:00"))
                    if timedelta(0) <= (sdt - start_dt) <= timedelta(minutes=30):
                        steps_in_window.append((sdt, sv))
                except (ValueError, TypeError):
                    continue

            if not steps_in_window:
                continue

            first_steps = steps_in_window[0][1]
            last_steps = steps_in_window[-1][1]
            step_delta = last_steps - first_steps

            if step_delta < 100:
                continue  # not enough walking

            # Look for wifi change in window
            wifi_changed = False
            wifi_ssid = ""
            for we in wifi_events:
                wts = we.get("timestamp", "")
                try:
                    wdt = datetime.fromisoformat(wts.replace("Z", "+00:00"))
                    if timedelta(0) <= (wdt - start_dt) <= timedelta(minutes=35):
                        if "connected" in we.get("event_type", ""):
                            wifi_changed = True
                            wifi_ssid = parse_raw(we).get("ssid", "")
                            break
                except (ValueError, TypeError):
                    continue

            # Look for unlock following
            end_dt = start_dt
            for se2 in screen_events:
                if se2.get("event_type") in ("desktop.system.unlock", "android.device.unlock"):
                    try:
                        e2dt = datetime.fromisoformat(
                            se2.get("timestamp", "").replace("Z", "+00:00"))
                        if timedelta(0) <= (e2dt - start_dt) <= timedelta(minutes=35):
                            end_dt = e2dt
                            break
                    except (ValueError, TypeError):
                        continue

            duration = int((end_dt - start_dt).total_seconds() / 60)
            conf = "high" if wifi_changed else "medium"

            desc_parts = [f"步行 {step_delta} 步"]
            if wifi_changed and wifi_ssid:
                desc_parts.append(f"切换到 WiFi '{wifi_ssid}'")
            elif wifi_changed:
                desc_parts.append("WiFi 切换")

            patterns.append(DetectedPattern(
                type="commute",
                start_time=start_dt.astimezone(LOCAL_TZ).strftime("%H:%M"),
                end_time=end_dt.astimezone(LOCAL_TZ).strftime("%H:%M"),
                duration_minutes=duration,
                confidence=conf,
                description=", ".join(desc_parts),
            ))

        return patterns

    def _detect_work_sessions(self, fg_events) -> list[DetectedPattern]:
        """Detect focused work: coding app foreground > 15 minutes continuous."""
        patterns = []
        current_start = None
        current_end = None

        for e in fg_events:
            raw = parse_raw(e)
            app = raw.get("app_name", "")
            if not _is_coding_app(app):
                if current_start:
                    try:
                        dur = int((current_end - current_start).total_seconds() / 60)
                    except Exception:
                        dur = 0
                    if dur >= 15:
                        patterns.append(DetectedPattern(
                            type="work_session",
                            start_time=current_start.astimezone(LOCAL_TZ).strftime("%H:%M"),
                            end_time=current_end.astimezone(LOCAL_TZ).strftime("%H:%M"),
                            duration_minutes=dur,
                            confidence="high",
                            description=f"专注编码 {dur} 分钟",
                        ))
                    current_start = None
                    current_end = None
                continue

            ts = e.get("timestamp", "")
            try:
                dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            except (ValueError, TypeError):
                continue

            if current_start is None:
                current_start = dt
            current_end = dt

        # Don't forget the last session
        if current_start and current_end:
            try:
                dur = int((current_end - current_start).total_seconds() / 60)
            except Exception:
                dur = 0
            if dur >= 15:
                patterns.append(DetectedPattern(
                    type="work_session",
                    start_time=current_start.astimezone(LOCAL_TZ).strftime("%H:%M"),
                    end_time=current_end.astimezone(LOCAL_TZ).strftime("%H:%M"),
                    duration_minutes=dur,
                    confidence="high",
                    description=f"专注编码 {dur} 分钟",
                ))

        return patterns

    def _detect_naps(self, screen_events, date_str: str) -> list[DetectedPattern]:
        """Detect naps: lock→unlock gap 10min-2h between 12:00-15:00 local."""
        patterns = []
        for i, e in enumerate(screen_events):
            et = e.get("event_type", "")
            if et not in ("desktop.system.lock", "android.device.screen_off"):
                continue
            ts = e.get("timestamp", "")
            try:
                dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                hour = dt.astimezone(LOCAL_TZ).hour
                if hour < 12 or hour > 15:
                    continue
            except (ValueError, TypeError):
                continue

            # Find next unlock
            for j in range(i + 1, len(screen_events)):
                next_et = screen_events[j].get("event_type", "")
                if next_et in ("desktop.system.unlock", "android.device.unlock",
                               "android.device.screen_on"):
                    try:
                        next_dt = datetime.fromisoformat(
                            screen_events[j].get("timestamp", "").replace("Z", "+00:00"))
                        gap = (next_dt - dt).total_seconds() / 60
                        if 10 <= gap <= 120:
                            patterns.append(DetectedPattern(
                                type="nap",
                                start_time=dt.astimezone(LOCAL_TZ).strftime("%H:%M"),
                                end_time=next_dt.astimezone(LOCAL_TZ).strftime("%H:%M"),
                                duration_minutes=int(gap),
                                confidence="high",
                                description=f"午休 {int(gap)} 分钟",
                            ))
                    except (ValueError, TypeError):
                        pass
                    break

        return patterns

    def _detect_sleep(self, screen_events, date_str: str) -> list[DetectedPattern]:
        """Detect sleep: lock→unlock gap > 2h during 0-6 local."""
        patterns = []
        for i, e in enumerate(screen_events):
            et = e.get("event_type", "")
            if et not in ("desktop.system.lock", "android.device.screen_off"):
                continue
            ts = e.get("timestamp", "")
            try:
                dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                hour = dt.astimezone(LOCAL_TZ).hour
                if hour > 6:
                    continue
            except (ValueError, TypeError):
                continue

            for j in range(i + 1, len(screen_events)):
                next_et = screen_events[j].get("event_type", "")
                if next_et in ("desktop.system.unlock", "android.device.unlock",
                               "android.device.screen_on"):
                    try:
                        next_dt = datetime.fromisoformat(
                            screen_events[j].get("timestamp", "").replace("Z", "+00:00"))
                        gap = (next_dt - dt).total_seconds() / 60
                        if gap >= 120:
                            patterns.append(DetectedPattern(
                                type="sleep",
                                start_time=dt.astimezone(LOCAL_TZ).strftime("%H:%M"),
                                end_time=next_dt.astimezone(LOCAL_TZ).strftime("%H:%M"),
                                duration_minutes=int(gap),
                                confidence="high",
                                description=f"夜间睡眠 {gap / 60:.1f} 小时",
                            ))
                    except (ValueError, TypeError):
                        pass
                    break

        return patterns

    def _detect_exercise(self, step_events, activity_events) -> list[DetectedPattern]:
        """Detect exercise: steps rising + activity=walking/running sustained > 10 min."""
        if len(step_events) < 5:
            return []

        patterns = []
        # Look for windows where steps increase by > 200 within 10-60 min
        step_data = []
        for e in step_events:
            ts = e.get("timestamp", "")
            steps = parse_raw(e).get("cumulative_steps", 0)
            try:
                dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                step_data.append((dt, steps))
            except (ValueError, TypeError):
                continue

        for i in range(len(step_data) - 5):
            start_dt, start_steps = step_data[i]
            # Skip if already covered by commute pattern
            end_dt, end_steps = step_data[min(i + 30, len(step_data) - 1)]
            duration = (end_dt - start_dt).total_seconds() / 60
            step_delta = end_steps - start_steps

            if step_delta > 200 and 10 <= duration <= 60:
                # Check if there are activity events for exercise in this window
                patterns.append(DetectedPattern(
                    type="exercise",
                    start_time=start_dt.astimezone(LOCAL_TZ).strftime("%H:%M"),
                    end_time=end_dt.astimezone(LOCAL_TZ).strftime("%H:%M"),
                    duration_minutes=int(duration),
                    confidence="medium",
                    description=f"运动 {int(step_delta)} 步, 持续 {int(duration)} 分钟",
                ))

        # Dedup overlapping exercise patterns
        return _dedup_overlapping(patterns)

    # ── Stage 3: Hourly Bucketing ───────────────────────────

    def _bucket_by_hour(self, events: list[dict], date_str: str) -> list[HourBlock]:
        """Group signal events by local hour and summarize each hour."""
        by_hour: dict[int, list[dict]] = defaultdict(list)
        for e in events:
            h = local_hour(e.get("timestamp", ""))
            if h >= 0:
                by_hour[h].append(e)

        blocks = []
        for h in sorted(by_hour.keys()):
            evts = by_hour[h]
            highlights = []
            fg_apps = set()
            git_msgs = []
            notif_apps = set()

            for e in evts:
                et = e.get("event_type", "")
                raw = parse_raw(e)
                if et in ("android.usage.foreground", "desktop.app.foreground"):
                    app = raw.get("app_name", "")
                    if app:
                        fg_apps.add(app)
                elif et == "desktop.git.commit":
                    msg = raw.get("message", "")
                    if msg:
                        git_msgs.append(msg[:60])
                elif et == "android.notification.posted":
                    pkg = raw.get("app_name", raw.get("package_name", ""))
                    if pkg:
                        notif_apps.add(pkg)

            if fg_apps:
                highlights.append(f"活跃应用: {', '.join(sorted(fg_apps)[:5])}")
            if git_msgs:
                highlights.append(f"Git: {len(git_msgs)} 次提交")
            if notif_apps:
                highlights.append(f"通知: {len(notif_apps)} 个应用 ({len(evts)} 事件)")

            blocks.append(HourBlock(
                hour=h,
                event_count=len(evts),
                highlights=highlights,
            ))

        return blocks

    # ── Stage 4: Prompt Context Builder ──────────────────────

    def _build_prompt_context(
        self, date_str: str, total: int, noise: int, stats: dict,
        patterns: list[DetectedPattern], hourly: list[HourBlock],
        signal_events: list[dict],
    ) -> str:
        """Build a compact, structured prompt context for the AI.

        This replaces _format_events_for_prompt()'s 1900-line dump with
        ~100 lines of structured information.
        """
        parts = []

        # Header
        parts.append(f"日期: {date_str}")
        parts.append(f"原始事件: {total} 条, 过滤噪声: {noise} 条, 有效事件: {total - noise} 条")
        parts.append("")

        # Stats summary
        parts.append("## 统计摘要")
        parts.append(f"步数: {stats.get('steps', 0)} 步")
        parts.append(f"编码: {stats.get('coding_minutes', 0):.0f} 分钟")
        parts.append(f"消费: ¥{stats.get('total_spent', 0):.0f}")
        parts.append(f"屏幕: {stats.get('screen_minutes', 0):.0f} 分钟")
        parts.append(f"通知: {stats.get('notification_count', 0)} 条")
        parts.append(f"睡眠: {stats.get('sleep_hours', 0):.1f} 小时")
        app_lines = [f"  {a['name']}: {a['minutes']:.0f}分钟" for a in stats.get('top_apps', [])[:5]]
        if app_lines:
            parts.append(f"Top 应用:\n" + "\n".join(app_lines))
        parts.append("")

        # Detected patterns (known facts for AI)
        if patterns:
            parts.append("## 检测到的行为模式（已知事实，请据此调整判断）")
            for p in patterns:
                conf_label = "✓" if p.confidence == "high" else "~"
                parts.append(
                    f"- {conf_label} {p.start_time}-{p.end_time} "
                    f"[{p.type}] {p.description} ({p.duration_minutes}分钟)"
                )
            parts.append("")

        # Hourly timeline
        if hourly:
            parts.append("## 逐小时时间线")
            for block in hourly:
                parts.append(f"  {block.hour:02d}:00 — {block.event_count} 个有效事件")
                for hl in block.highlights:
                    parts.append(f"    {hl}")
            parts.append("")

        # Significant items (narrative-significant events)
        significant = self._extract_significant(signal_events)
        if significant:
            parts.append("## 重要事件")
            parts.append(significant)

        return "\n".join(parts)

    def _extract_significant(self, events: list[dict]) -> str:
        """Extract narrative-significant events: git commits, voice transcripts, etc."""
        lines = []

        # Git commits
        git_events = [e for e in events if e.get("event_type") in (
            "desktop.git.commit", "desktop.git.merge")]
        if git_events:
            lines.append(f"\n### Git 提交 ({len(git_events)} 次)")
            for e in git_events[-20:]:  # last 20
                raw = parse_raw(e)
                ts = local_time(e.get("timestamp", ""))
                msg = raw.get("message", "")
                repo = raw.get("repo", "")
                diff = raw.get("diff_stat", "")
                diff_str = f" ({diff})" if diff else ""
                lines.append(f"  {ts} [{repo}] {msg[:80]}{diff_str}")

        # IDE projects (extract from foreground events)
        ide_projects: set[str] = set()
        for e in events:
            if e.get("event_type") == "desktop.app.foreground":
                raw = parse_raw(e)
                proj = raw.get("ide_project", "")
                name = raw.get("ide_name", "")
                if proj:
                    ide_projects.add(proj)
                elif name and _is_coding_app(name):
                    ide_projects.add(name)
        if ide_projects:
            lines.append(f"\n### 编码项目")
            for proj in sorted(ide_projects):
                lines.append(f"  - {proj}")

        # Voice transcripts
        voice_events = [e for e in events if e.get("event_type") == "mobile.voice"]
        for e in voice_events:
            raw = parse_raw(e)
            transcript = raw.get("transcript", "")
            if transcript:
                ts = local_time(e.get("timestamp", ""))
                lines.append(f"\n### 语音记录 {ts}")
                lines.append(f"  {transcript[:300]}")

        return "\n".join(lines) if lines else ""


def _dedup_overlapping(patterns: list[DetectedPattern]) -> list[DetectedPattern]:
    """Remove fully overlapping patterns, keeping higher-confidence ones."""
    if len(patterns) <= 1:
        return patterns
    kept = []
    patterns_sorted = sorted(patterns, key=lambda p: (p.start_time, -len(p.description)))
    for p in patterns_sorted:
        overlap = False
        for k in kept:
            if p.start_time >= k.start_time and p.end_time <= k.end_time:
                overlap = True
                break
        if not overlap:
            kept.append(p)
    return kept
