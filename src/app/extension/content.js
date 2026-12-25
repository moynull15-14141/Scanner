// Injected only on user invocation via activeTab + scripting.
const BLOCKED = /password|otp|captcha|signature|pin|consent/i;
const ALIASES = {
  full_name: ["full name", "name", "পুরো নাম", "নাম"],
  date_of_birth: ["date of birth", "dob", "জন্ম তারিখ"],
  document_number: ["passport number", "document number", "পাসপোর্ট নম্বর"],
  email: ["email", "ইমেইল"],
  phone: ["phone", "mobile", "ফোন"],
};
function labelFor(el) {
  const byId = el.id && document.querySelector(`label[for="${el.id}"]`);
  return (byId?.textContent || el.getAttribute("aria-label") ||
    el.placeholder || el.name || el.id || "").trim().toLowerCase();
}
function detect() {
  const fields = [];
  document.querySelectorAll("input, select, textarea").forEach((el) => {
    if (el.type === "hidden" || el.offsetParent === null) return;
    const label = labelFor(el);
    let source = null, confidence = 0;
    for (const [key, aliases] of Object.entries(ALIASES)) {
      if (aliases.some((a) => label.includes(a))) {
        if (source) { confidence = 0.4; } // ambiguous
        else { source = key; confidence = 0.95; }
      }
    }
    fields.push({ target: el.name || el.id, label, type: el.type || el.tagName,
      source_key: source, confidence,
      blocked: BLOCKED.test(label) || el.type === "password",
      has_value: Boolean(el.value) });
  });
  const fingerprint = fields.map((f) => f.target + ":" + f.type).join("|");
  return { fields, fingerprint, origin: location.origin };
}
function fill(approved) {
  const report = { filled: [], skipped: [], failed: [] };
  for (const [target, value] of Object.entries(approved)) {
    const el = document.querySelector(
      `[name="${target}"], #${CSS.escape(target)}`);
    if (!el || BLOCKED.test(labelFor(el)) || el.type === "password") {
      report.failed.push(target); continue;
    }
    if (el.value && el.type !== "checkbox") {
      report.skipped.push(target); continue; // never overwrite silently
    }
    const setter = Object.getOwnPropertyDescriptor(
      el.tagName === "SELECT" ? HTMLSelectElement.prototype
        : HTMLInputElement.prototype, "value")?.set;
    if (el.type === "checkbox" || el.type === "radio")
      el.checked = value === "/Yes" || value === "yes" || el.value === value;
    else if (setter) setter.call(el, value); else el.value = value;
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
    report.filled.push(target);
  }
  return report;
}
chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg.type === "detect") sendResponse(detect());
  if (msg.type === "fill") sendResponse(fill(msg.approved));
});

// PH-11.01: contextual inline suggestions on focus (explicit activation only;
// content script is injected after user invokes the extension).
let inlinePanel = null;
function showInline(el) {
  const label = labelFor(el);
  if (BLOCKED.test(label) || el.type === "password") return;
  hideInline();
  inlinePanel = document.createElement("div");
  inlinePanel.id = "scaner-inline";
  inlinePanel.style.cssText = "position:absolute;z-index:2147483647;" +
    "background:#0f2a43;color:#fff;padding:8px;border-radius:8px;" +
    "font:13px sans-serif;box-shadow:0 4px 16px rgba(0,0,0,.35)";
  const rect = el.getBoundingClientRect();
  inlinePanel.style.left = (rect.left + window.scrollX) + "px";
  inlinePanel.style.top = (rect.bottom + window.scrollY + 4) + "px";
  const heading = document.createElement("div");
  heading.textContent = "SCANER \u00b7 " + (label || el.name || "");
  inlinePanel.appendChild(heading);
  const status = document.createElement("div");
  inlinePanel.appendChild(status);
  for (const [act, text] of [["one", "Fill This Field"],
                             ["all", "Fill All Matched Fields"]]) {
    const button = document.createElement("button");
    button.type = "button";
    button.dataset.act = act;
    button.textContent = text;
    button.onclick = async () => {
      // Step 1: preview only. Nothing is confirmed or written yet.
      const preview = await chrome.runtime.sendMessage({
        type: "inline-preview", mode: act,
        target: el.name || el.id, origin: location.origin,
        fingerprint: detect().fingerprint });
      if (!preview || preview.error || !preview.nonce) {
        status.textContent = "Preview unavailable: " +
          (preview?.error || "no eligible value");
        return;
      }
      status.textContent = "Proposed: " +
        JSON.stringify(preview.proposed || {});
      const confirm = document.createElement("button");
      confirm.type = "button";
      confirm.textContent = "Confirm fill";
      confirm.onclick = async () => {
        // Step 2: explicit user approval; re-detect before writing.
        const now = detect();
        if (now.fingerprint !== preview.fingerprint ||
            now.origin !== location.origin) {
          status.textContent = "Form changed; fill rejected.";
          return;
        }
        const result = await chrome.runtime.sendMessage({
          type: "inline-confirm", nonce: preview.nonce,
          origin: location.origin, fingerprint: now.fingerprint });
        const report = fill(result?.approved_fields || {});
        status.textContent = "Filled " + report.filled +
          ", skipped " + report.skipped + ", failed " + report.failed;
      };
      inlinePanel.appendChild(confirm);
    };
    inlinePanel.appendChild(button);
  }
  document.body.appendChild(inlinePanel);
}
function hideInline() { inlinePanel?.remove(); inlinePanel = null; }
document.addEventListener("focusin", (e) => {
  if (e.target.matches?.("input, select, textarea")) showInline(e.target);
});
document.addEventListener("focusout", () =>
  setTimeout(hideInline, 300));
// Dynamic / multi-step forms: re-detect when DOM changes.
new MutationObserver(() => {
  chrome.runtime.sendMessage({ type: "form-changed", ...detect() })
    .catch(() => {});
}).observe(document.body, { childList: true, subtree: true });
