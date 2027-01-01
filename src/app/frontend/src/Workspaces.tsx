import { useEffect, useState } from "react";
import { api } from "./api";
import Cases from "./Cases";
import MobileCapture from "./MobileCapture";

// Dedicated workspaces reusing existing APIs/components (PH-12.04A).
export function TemplatesWorkspace() {
  const [templates, setTemplates] = useState<any[]>([]);
  const [status, setStatus] = useState("");
  const load = () => api("/api/v1/templates").then((r: any) =>
    setTemplates(r.templates || []));
  useEffect(() => { load(); }, []);
  const create = async () => {
    await api("/api/v1/templates", { method: "POST", body: JSON.stringify({
      name: "Service letter",
      body_en: "**Service Letter**\nDear {{full_name}}, reference {{secret_note}}.",
      body_bn: "**সেবা পত্র**\nপ্রিয় {{full_name}}।" }) });
    setStatus("Template created"); load();
  };
  return (<main className="card"><h2>Templates</h2>
    {status && <p className="ok">{status}</p>}
    <button className="primary inline" onClick={create}>Create template</button>
    {templates.map((t) => <p key={t.id}>{t.name} v{t.version} — {t.placeholders?.join(", ")}</p>)}
    {!templates.length && <p>No templates yet.</p>}</main>);
}

export function BatchWorkspace() {
  const [docs, setDocs] = useState<any[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [status, setStatus] = useState("");
  useEffect(() => { api("/api/v1/documents").then((r: any) =>
    setDocs(r.documents || [])); }, []);
  const run = async () => {
    const recipe: any = await api("/api/v1/templates/recipes", {
      method: "POST", body: JSON.stringify(
        { name: "Compress batch", steps: [{ operation: "pdf_compress" }] }) });
    const batch: any = await api("/api/v1/templates/batch", {
      method: "POST", body: JSON.stringify(
        { recipe_id: recipe.id, document_ids: selected }) });
    setStatus(`Batch started: ${batch.job_ids.length} job(s) — see Jobs`);
  };
  return (<main className="card"><h2>Batch &amp; Workflows</h2>
    {status && <p className="ok">{status}</p>}
    {docs.map((d) => <label key={d.id}>
      <input type="checkbox" checked={selected.includes(d.id)}
        onChange={(e) => setSelected(e.target.checked
          ? [...selected, d.id] : selected.filter((x) => x !== d.id))} />
      {d.title}</label>)}
    {!docs.length && <p>No documents to batch.</p>}
    <button className="primary inline" onClick={run}
      disabled={!selected.length}>Run batch</button></main>);
}

export function SharingWorkspace() {
  const [collections, setCollections] = useState<any[]>([]);
  const [status, setStatus] = useState("");
  const load = () => api("/api/v1/admin/collections").then((r: any) =>
    setCollections(r.collections || []));
  useEffect(() => { load(); }, []);
  const create = async () => {
    const row: any = await api("/api/v1/admin/collections", {
      method: "POST", body: JSON.stringify({ title: "Document request" }) });
    setStatus(`Collection request created (upload-only): ${row.id}`); load();
  };
  const review = async (id: string, action: string) => {
    await api(`/api/v1/admin/collections/${id}/review?action=${action}`,
      { method: "POST" });
    setStatus(`Collection ${action}ed — document remains unverified`); load();
  };
  return (<main className="card"><h2>Sharing &amp; Collection</h2>
    {status && <p className="ok">{status}</p>}
    <button className="primary inline" onClick={create}>
      Create collection request</button>
    {collections.map((c) => <p key={c.id}>{c.title} — {c.status}
      {c.status === "received_pending_review" && <>
        <button onClick={() => review(c.id, "accept")}>Accept</button>
        <button onClick={() => review(c.id, "reject")}>Reject</button></>}
    </p>)}
    <p>Share links are created from Cases with preview, scope, expiry
      and revocation. View-only links cannot download.</p></main>);
}

/**
 * Device diagnostics and controls (REC-07 section 8, F-UX-003).
 *
 * What was here before was a list of four sentences written at build time:
 * "hardware verified: no", "Environment-blocked: desktop Chrome/Edge
 * validation pending (PH-12.05)", "Source-only: Windows UIA validation
 * pending (PH-12.05)". None of them was measured. They were accurate when
 * they were typed and would have stayed on the screen unchanged if a
 * scanner had been plugged in, if the extension had been installed, or if
 * any of it had broken -- which is what section 8 means by a fabricated
 * health indicator.
 *
 * Every state below is read from an endpoint that measures it, and where
 * something genuinely is not measured here, it says that instead of
 * guessing.
 */
const DIAGNOSTIC_WORDS: Record<string, string> = {
  connected: "Connected", available: "Available", busy: "Busy",
  offline: "Offline", unsupported: "Unsupported",
  not_configured: "Not configured",
  permission_required: "Permission required",
  environment_blocked: "Blocked by this environment",
  hardware_unverified: "Hardware unverified",
};

function tone(status: string) {
  if (status === "connected" || status === "available") return "ok";
  if (status === "unsupported" || status === "offline") return "error";
  return "warning";
}

export function DevicesWorkspace() {
  const [scanner, setScanner] = useState<any>(null);
  const [mobile, setMobile] = useState<any>(null);
  const [error, setError] = useState("");

  const load = () => Promise.all([
    api("/api/v1/scanner/devices"),
    api("/api/v1/mobile/lan"),
  ]).then(([s, m]: any[]) => { setScanner(s); setMobile(m); setError(""); })
    .catch((e: Error) => setError(String(e.message)));

  useEffect(() => { void load(); }, []);

  const adapters: any[] = scanner?.adapters ?? [];
  const found: any[] = scanner?.devices ?? [];

  return (<main className="card"><h2>Devices</h2>
    {error && <p className="error">{error}</p>}
    <div className="controls">
      <button onClick={() => void load()}>Re-check devices</button>
    </div>
    <div className="stats">
      {adapters.map((a: any) => (
        <div className="stat" key={a.adapter}>
          <b>{a.adapter === "wia" ? "Scanner (Windows)"
            : a.adapter === "twain" ? "Scanner (TWAIN)"
            : "Scanner (test device)"}</b>{" "}
          <span className={`badge ${tone(a.status)}`}>
            {DIAGNOSTIC_WORDS[a.status] ?? a.status}
          </span>
          <p>{a.devices} device{a.devices === 1 ? "" : "s"} found</p>
          {a.detail && <p className="tagline">{a.detail}</p>}
        </div>))}
      <div className="stat"><b>Mobile capture</b>{" "}
        <span className={`badge ${tone(mobile?.status ?? "not_configured")}`}>
          {DIAGNOSTIC_WORDS[mobile?.status ?? "not_configured"]
            ?? mobile?.status}
        </span>
        <p>{mobile?.enabled
          ? `Listening on ${mobile.base_url}`
          : (mobile?.detail ?? "Off.")}</p>
      </div>
      <div className="stat"><b>Browser extension</b>{" "}
        <span className="badge">Not measured here</span>
        <p className="tagline">
          Whether the extension is installed is something only the browser
          knows, and SCANER is not asked. Open the extension to see its
          own connection state.
        </p>
      </div>
      <div className="stat"><b>Desktop autofill companion</b>{" "}
        <span className="badge">Not measured here</span>
        <p className="tagline">
          The companion connects to SCANER rather than the other way round.
          Its state is shown in the companion window.
        </p>
      </div>
    </div>
    {found.length > 0 && (
      <p className={found.some((d: any) => d.hardware) ? "ok" : "warning"}>
        {found.some((d: any) => d.hardware)
          ? "A real scanner is connected."
          : "No real scanner is connected. Only SCANER's built-in test "
            + "device is available, and it generates pages rather than "
            + "scanning them."}
      </p>)}
    <MobileCapture /></main>);
}

export { Cases };
