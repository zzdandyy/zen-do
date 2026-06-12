// Zendo Browser Extension — Background Service Worker
// Tracks active tab URL, title, and time spent. Sends events to desktop agent.

const AGENT_URL = "http://localhost:19199/event";
const MIN_VISIT_MS = 2000; // ignore tabs open for < 2 seconds

let currentTab = null;
let enterTime = null;

// ─── Tab Tracking ──────────────────────────────

async function recordVisit(tab, durationMs) {
  if (!tab || !tab.url) return;
  if (tab.url.startsWith("chrome://") || tab.url.startsWith("about:")) return;
  if (durationMs < MIN_VISIT_MS) return;

  try {
    await fetch(AGENT_URL, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        event_type: "desktop.browser.visit",
        raw: {
          url: tab.url,
          title: tab.title || "",
          duration_ms: durationMs,
        },
      }),
    });
  } catch {
    // Agent not running — silent ignore
  }
}

async function onTabSwitch(tabId) {
  const now = Date.now();

  // Record the tab we're leaving
  if (currentTab && enterTime) {
    const duration = now - enterTime;
    await recordVisit(currentTab, duration);
  }

  // Enter new tab
  try {
    const tab = await chrome.tabs.get(tabId);
    currentTab = { url: tab.url, title: tab.title };
    enterTime = now;
  } catch {
    currentTab = null;
    enterTime = null;
  }
}

async function onTabUpdate(tabId, changeInfo, tab) {
  // URL changed in the active tab
  if (changeInfo.url && tab.active) {
    const now = Date.now();
    if (currentTab && enterTime) {
      await recordVisit(currentTab, now - enterTime);
    }
    currentTab = { url: changeInfo.url, title: tab.title };
    enterTime = now;
  }
  // Title updated
  if (changeInfo.title && tab.active && currentTab) {
    currentTab.title = changeInfo.title;
  }
}

// ─── Idle Tracking ─────────────────────────────

chrome.idle.onStateChanged.addListener(async (state) => {
  // Record current tab before going idle
  if (state !== "active" && currentTab && enterTime) {
    await recordVisit(currentTab, Date.now() - enterTime);
    currentTab = null;
    enterTime = null;
  }

  try {
    await fetch(AGENT_URL, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        event_type: "desktop.browser.idle",
        raw: { state },
      }),
    });
  } catch {
    // silent
  }

  // Reset on return from idle
  if (state === "active") {
    try {
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
      if (tab) {
        currentTab = { url: tab.url, title: tab.title };
        enterTime = Date.now();
      }
    } catch {
      // ignore
    }
  }
});

// ─── Init ──────────────────────────────────────

async function init() {
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (tab && tab.url) {
      currentTab = { url: tab.url, title: tab.title };
      enterTime = Date.now();
    }
  } catch {
    // ignore
  }
}

// ─── Listeners ─────────────────────────────────

chrome.tabs.onActivated.addListener((info) => onTabSwitch(info.tabId));
chrome.tabs.onUpdated.addListener(onTabUpdate);

init();
