import { useEffect, useState } from "react";
import { api } from "./api";
import type { Strings } from "./i18n";

interface Item { id: string; title?: string; display_name?: string;
  name?: string }

export default function FillForm({ t }: { t: Strings }) {
  const [profiles, setProfiles] = useState<Item[]>([]);
  const [docs, setDocs] = useState<Item[]>([]);
  const [templates, setTemplates] = useState<Item[]>([]);
  const [profileId, setProfileId] = useState("");
  const [documentId, setDocumentId] = useState("");
  const [templateId, setTemplateId] = useState("");
  const [fields, setFields] = useState<{ name: string; type: string }[]>([]);
  const [sources, setSources] = useState<Record<string, string>>({});
  const [preview, setPreview] = useState<{
    proposed: Record<string, string>;
    blocked: { target: string }[]; missing: string[];
    binding: string } | null>(null);
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    api<{ profiles: Item[] }>("/api/v1/profiles")
      .then((r) => setProfiles(r.profiles)).catch(() => undefined);
    api<{ documents: Item[] }>("/api/v1/documents")
      .then((r) => setDocs(r.documents)).catch(() => undefined);
    api<{ templates: Item[] }>("/api/v1/forms/templates")
      .then((r) => setTemplates(r.templates)).catch(() => undefined);
  }, []);

  async function discover(id: string) {
    setDocumentId(id);
    const r = await api<{ fields: { name: string; type: string }[] }>(
      `/api/v1/forms/discover/${id}`);
    setFields(r.fields);
  }

  async function makeTemplate() {
    const mappings = fields.map((f) => (
      { target: f.name, source_key: sources[f.name] || f.name }));
    const r = await api<{ id: string }>("/api/v1/forms/templates", {
      method: "POST",
      body: JSON.stringify({ name: t.uiFormTemplate, mappings }) });
    setTemplateId(r.id);
    setStatus(`Template v created`);
  }

  async function runPreview() {
    setError("");
    try {
      setPreview(await api("/api/v1/forms/preview", { method: "POST",
        body: JSON.stringify({ profile_id: profileId,
          template_id: templateId, document_id: documentId }) }));
    } catch (err) { setError(String((err as Error).message)); }
  }

  async function confirm() {
    if (!preview) return;
    const r = await api<{ document_id: string }>("/api/v1/forms/confirm", {
      method: "POST",
      body: JSON.stringify({ profile_id: profileId, template_id: templateId,
        document_id: documentId, binding: preview.binding }) });
    setStatus(`${t.saved}: ${r.document_id}`);
  }

  const select = (label: string, value: string,
    set: (v: string) => void, items: Item[],
    name: (i: Item) => string) => (
    <label>{label}<select value={value}
      onChange={(e) => set(e.target.value)}>
      <option value="">—</option>
      {items.map((i) => <option key={i.id} value={i.id}>{name(i)}</option>)}
    </select></label>);

  return (
    <section className="card">
      <h2>{t.fillForm}</h2>
      {error && <p className="error">{error}</p>}
      {status && <p className="ok">{status}</p>}
      {select(t.profileName, profileId, setProfileId, profiles,
        (i) => i.display_name || i.id)}
      <label>{t.pdfForm}<select value={documentId}
        onChange={(e) => discover(e.target.value)}>
        <option value="">—</option>
        {docs.map((d) => <option key={d.id} value={d.id}>{d.title}</option>)}
      </select></label>
      {fields.length > 0 && <div>
        <h4>{t.discoveredFields}</h4>
        {fields.map((f) => <label key={f.name}>{f.name} ({f.type}) ← source
          <input value={sources[f.name] ?? f.name}
            onChange={(e) => setSources(
              { ...sources, [f.name]: e.target.value })} /></label>)}
        <button onClick={makeTemplate}>{t.createMappingTemplate}</button>
      </div>}
      {select(t.templates, templateId, setTemplateId, templates,
        (i) => i.name || i.id)}
      <button className="primary inline" onClick={runPreview}>
        {t.preview}</button>
      {preview && <div>
        <h4>{t.proposedValues}</h4>
        {Object.entries(preview.proposed).map(([k, v]) => (
          <p key={k}>{k}: <strong>{v}</strong>{" "}
            <button onClick={() => navigator.clipboard.writeText(v)}>
              {t.copy}</button></p>))}
        {preview.blocked.map((b) => <p key={b.target} className="error">
          Blocked: {b.target}</p>)}
        {preview.missing.map((m) => <p key={m}>Missing: {m}</p>)}
        <button className="primary inline" onClick={confirm}>
          Confirm fill</button>
      </div>}
    </section>
  );
}
