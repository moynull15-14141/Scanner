// Native messaging bridge to the authenticated local SCANER service.
chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg.type === "native") {
    const port = chrome.runtime.connectNative("com.scaner.host");
    port.onMessage.addListener((response) => { sendResponse(response); port.disconnect(); });
    port.onDisconnect.addListener(() =>
      sendResponse({ error: "native_host_unavailable" }));
    port.postMessage(msg.payload);
    return true;
  }
});

// Inline-fill and form-changed handlers (PH-12.05A): every content-script
// message now has a functional background handler that forwards through
// the native host with the scoped token; confirmation binding and
// eligibility are enforced server-side, and the content script
// revalidates the live control immediately before writing.
function nativeRequest(payload) {
  return new Promise((resolve) => {
    const port = chrome.runtime.connectNative("com.scaner.host");
    port.onMessage.addListener((r) => { resolve(r); port.disconnect(); });
    port.onDisconnect.addListener(() =>
      resolve({ error: "native_host_unavailable" }));
    port.postMessage(payload);
  });
}
chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg.type === "inline-preview") {
    // Preview only; confirmation requires a separate explicit user action.
    nativeRequest({ action: "extension_preview", origin: msg.origin,
      tab_id: sender.tab?.id, fingerprint: msg.fingerprint,
      profile_id: msg.profile_id, mode: msg.mode, target: msg.target })
      .then((preview) => sendResponse(
        { ...preview, fingerprint: msg.fingerprint }));
    return true;
  }
  if (msg.type === "inline-confirm") {
    nativeRequest({ action: "extension_confirm", nonce: msg.nonce,
      origin: msg.origin, tab_id: sender.tab?.id,
      fingerprint: msg.fingerprint }).then(sendResponse);
    return true;
  }
  if (msg.type === "form-changed") {
    // Invalidate any outstanding preview for this tab/origin.
    nativeRequest({ action: "extension_invalidate",
      tab_id: sender.tab?.id, origin: msg.origin,
      fingerprint: msg.fingerprint }).then(sendResponse);
    return true;
  }
  if (msg.type === "profile-search") {
    nativeRequest({ action: "profile_search", query: msg.query || "" })
      .then(sendResponse);
    return true;
  }
});
