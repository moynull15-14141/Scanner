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
