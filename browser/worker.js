chrome.runtime.onMessage.addListener((message, sender, respond) => {
  const tab = sender.tab?.id;
  if (!Number.isInteger(tab) || sender.frameId !== 0 || message.type !== "hakimi-desktop") {
    return false;
  }
  const origin = new URL(sender.url).origin;
  if (origin !== "https://gemini.google.com") return false;
  (async () => {
    const slot = `session:${tab}`;
    const stored = (await chrome.storage.session.get(slot))[slot];
    if (message.probe === true) return { active: Boolean(stored) };
    const token = /^[A-Za-z0-9_-]{32}$/.test(message.token || "") ? message.token : stored;
    if (!token) return { inactive: true };
    if (token !== stored) await chrome.storage.session.set({ [slot]: token });
    const res = await fetch("http://127.0.0.1:17643/session", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Hakimi-Session": token },
      body: JSON.stringify({ ...message.state, tab }),
      signal: AbortSignal.timeout(3500),
    });
    if (res.status === 403) {
      await chrome.storage.session.remove(slot);
      try { await chrome.tabs.update(tab, { muted: false }); } catch {}
      return { inactive: true };
    }
    if (!res.ok) return {};
    if (!sender.tab.mutedInfo?.muted) {
      try { await chrome.tabs.update(tab, { muted: true }); } catch {}
    }
    return { ...(await res.json()), bound: true };
  })().then(respond, () => respond({}));
  return true;
});
chrome.tabs.onRemoved.addListener((tab) => chrome.storage.session.remove(`session:${tab}`));
