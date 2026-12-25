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

export function DevicesWorkspace() {
  const [devices, setDevices] = useState<any[]>([]);
  useEffect(() => { api("/api/v1/scanner/devices").then((r: any) =>
    setDevices(r.devices || [])).catch(() => {}); }, []);
  return (<main className="card"><h2>Device Integrations</h2>
    <div className="stats">
      <div className="stat"><b>Scanner</b>
        {devices.map((d) => <p key={d.id}>{d.name} — hardware verified: no</p>)}
      </div>
      <div className="stat"><b>Browser Extension</b>
        <p>Environment-blocked: desktop Chrome/Edge validation pending (PH-12.05)</p></div>
      <div className="stat"><b>Desktop Autofill</b>
        <p>Source-only: Windows UIA validation pending (PH-12.05)</p></div>
      <div className="stat"><b>Mobile Capture</b>
        <p>Local pairing implemented; real-phone validation pending</p></div>
    </div>
    <MobileCapture /></main>);
}

export { Cases };
