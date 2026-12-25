let detected = null, nonce = null, tabId = null;
async function activeTab() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  return tab;
}
document.getElementById("detect").onclick = async () => {
  const tab = await activeTab(); tabId = tab.id;
  await chrome.scripting.executeScript({ target: { tabId }, files: ["content.js"] });
  detected = await chrome.tabs.sendMessage(tabId, { type: "detect" });
  document.getElementById("origin").textContent = detected.origin;
  const fieldsEl = document.getElementById("fields");
  fieldsEl.textContent = "";
  for (const f of detected.fields) {
    const row = document.createElement("p");
    row.textContent = `${f.target} → ${f.source_key || "unmapped"} ` +
      `(${f.confidence})${f.blocked ? " BLOCKED" : ""}`;
    fieldsEl.appendChild(row);
  }
};
document.getElementById("preview").onclick = async () => {
  const mappings = detected.fields.filter((f) => f.source_key && !f.blocked)
    .map((f) => ({ target: f.target, source_key: f.source_key }));
  const response = await chrome.runtime.sendMessage({ type: "native", payload: {
    action: "extension_preview",
    profile_id: document.getElementById("profile").value,
    mappings, origin: detected.origin, tab_id: tabId,
    fingerprint: detected.fingerprint } });
  nonce = response.nonce;
  const proposedEl = document.getElementById("proposed");
  proposedEl.textContent = "";
  for (const [k, v] of Object.entries(response.proposed || {})) {
    const row = document.createElement("p");
    row.textContent = `${k}: `;
    const bold = document.createElement("b");
    bold.textContent = String(v);
    row.appendChild(bold);
    proposedEl.appendChild(row);
  }
  document.getElementById("confirm").disabled = !nonce;
};
document.getElementById("confirm").onclick = async () => {
  const response = await chrome.runtime.sendMessage({ type: "native", payload: {
    action: "extension_confirm", nonce, origin: detected.origin,
    tab_id: tabId, fingerprint: detected.fingerprint } });
  const report = await chrome.tabs.sendMessage(tabId,
    { type: "fill", approved: response.approved_fields || {} });
  document.getElementById("report").textContent = JSON.stringify(report);
};
