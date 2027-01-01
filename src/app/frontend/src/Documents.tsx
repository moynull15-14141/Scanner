import { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import type { Strings } from "./i18n";

interface DocVersion { mime_type: string; size_bytes: number; sha256: string;
  page_count: number | null; version_no: number }
interface Doc { id: string; title: string; document_type: string;
  storage_area: string; expires_at: string | null; legal_hold?: boolean;
  current_version: DocVersion | null }
interface Version { id: string; version_no: number; operation: string;
  mime_type: string; size_bytes: number; created_at: string | null }

/** The versions behind a document, newest first. The vault held exactly one
 *  line about a document's history -- "v3" -- and no way to see what the
 *  other two were (§11). */
function VersionList({ t, versions }:
  { t: Strings; versions: Version[] }) {
  if (!versions.length) return <p><small>{t.noVersions}</small></p>;
  return (
    <ul className="version-list">
      {[...versions].reverse().map((v) => (
        <li key={v.id}>
          <strong>v{v.version_no}</strong> · {v.operation} · {v.mime_type}
          {" · "}{v.size_bytes} B
          {v.created_at ? ` · ${v.created_at.slice(0, 19).replace("T", " ")}`
            : ""}
        </li>))}
    </ul>);
}

export default function Documents({ t, role }: { t: Strings; role: string }) {
  const [docs, setDocs] = useState<Doc[]>([]);
  const [search, setSearch] = useState("");
  const [area, setArea] = useState("persistent");
  const [title, setTitle] = useState("");
  const [error, setError] = useState("");
  const [previewUrl, setPreviewUrl] = useState("");
  const [previewMime, setPreviewMime] = useState("");
  const [view, setView] = useState<"list" | "grid">("list");
  const [typeFilter, setTypeFilter] = useState("");
  const [areaFilter, setAreaFilter] = useState("");
  const [versionsOf, setVersionsOf] = useState("");
  const [versions, setVersions] = useState<Version[]>([]);
  const [allTypes, setAllTypes] = useState<string[]>([]);
  // The type list comes from an unfiltered read, once: deriving it from the
  // filtered list would remove every other option the moment one is chosen.
  useEffect(() => {
    api<{ documents: Doc[] }>("/api/v1/documents")
      .then((r) => setAllTypes(Array.from(new Set(
        r.documents.map((d) => d.document_type))).filter(Boolean).sort()))
      .catch(() => undefined);
  }, []);

  // The server already filters by type and storage area, so the filters go
  // into the query rather than thinning an over-fetched list in the browser.
  const load = useCallback(async () => {
    const params = new URLSearchParams({ search });
    if (typeFilter) params.set("document_type", typeFilter);
    if (areaFilter) params.set("storage_area", areaFilter);
    const r = await api<{ documents: Doc[] }>(`/api/v1/documents?${params}`);
    setDocs(r.documents);
  }, [search, typeFilter, areaFilter]);
  useEffect(() => { load().catch((e) => setError(String(e.message || e))); }, [load]);

  async function upload(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault(); setError("");
    const formEl = e.currentTarget;
    const fileInput = formEl.elements.namedItem("file") as HTMLInputElement;
    if (!fileInput.files?.length) return;
    const file = fileInput.files[0];
    const params = new URLSearchParams({ filename: file.name, title,
      storage_area: area });
    try {
      const res = await fetch(`/api/v1/documents?${params}`,
        { method: "POST", body: file,
        credentials: "same-origin",
        headers: { "x-csrf-token": sessionStorage.getItem("csrf") || "" } });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.title || data.code || `HTTP ${res.status}`);
      formEl.reset(); setTitle("");
      await load();
    } catch (err) { setError(String((err as Error).message)); }
  }

  async function preview(doc: Doc) {
    const res = await fetch(`/api/v1/documents/${doc.id}/preview`,
      { credentials: "same-origin" });
    if (!res.ok) { setError(`Preview failed: HTTP ${res.status}`); return; }
    const blob = await res.blob();
    setPreviewMime(doc.current_version?.mime_type || "");
    setPreviewUrl(URL.createObjectURL(blob));
  }

  async function download(doc: Doc) {
    const res = await fetch(`/api/v1/documents/${doc.id}/download`,
      { credentials: "same-origin" });
    if (!res.ok) { setError(`Download failed: HTTP ${res.status}`); return; }
    const blob = await res.blob();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = doc.title;
    a.click();
    URL.revokeObjectURL(a.href);
  }

  async function showVersions(doc: Doc) {
    if (versionsOf === doc.id) { setVersionsOf(""); setVersions([]); return; }
    const r = await api<{ versions: Version[] }>(
      `/api/v1/documents/${doc.id}/versions`);
    setVersions(r.versions);
    setVersionsOf(doc.id);
  }

  const shown = docs;

  function expiryBadge(d: Doc) {
    if (!d.expires_at) return null;
    const expired = new Date(d.expires_at).getTime() < Date.now();
    return <span className={"badge " + (expired ? "badge-danger"
      : "badge-warn")}>
      {expired ? t.expiredDoc : t.expiresOn} {d.expires_at.slice(0, 10)}
    </span>;
  }

  async function remove(doc: Doc) {
    try {
      await api(`/api/v1/documents/${doc.id}`, { method: "DELETE" });
      await load();
    } catch (err) { setError(String((err as Error).message)); }
  }

  return (
    <section className="card wide">
      <h2>{t.documents}</h2>
      {error && <p className="error">{error}</p>}
      <form onSubmit={upload}>
        <label>{t.chooseFile}
          <input name="file" type="file" accept=".jpg,.jpeg,.png,.pdf" required /></label>
        <label>{t.title}<input value={title}
          onChange={(e) => setTitle(e.target.value)} /></label>
        <label>{t.storageArea}
          <select value={area} onChange={(e) => setArea(e.target.value)}>
            <option value="persistent">{t.persistent}</option>
            <option value="temporary">{t.temporary}</option>
          </select></label>
        <button className="primary" type="submit">{t.upload}</button>
      </form>
      <div className="controls">
        <label>{t.search}<input value={search}
          onChange={(e) => setSearch(e.target.value)} /></label>
        <label>{t.documentTypeFilter}
          <select value={typeFilter}
            onChange={(e) => setTypeFilter(e.target.value)}>
            <option value="">{t.anyType}</option>
            {allTypes.map((x) => <option key={x} value={x}>{x}</option>)}
          </select></label>
        <label>{t.storageArea}
          <select value={areaFilter}
            onChange={(e) => setAreaFilter(e.target.value)}>
            <option value="">{t.anyArea}</option>
            <option value="persistent">{t.persistent}</option>
            <option value="temporary">{t.temporary}</option>
          </select></label>
        <button aria-pressed={view === "list"}
          onClick={() => setView("list")}>{t.listView}</button>
        <button aria-pressed={view === "grid"}
          onClick={() => setView("grid")}>{t.gridView}</button>
      </div>
      {shown.length === 0 && <p>{t.noDocuments}</p>}
      {view === "grid" && <div className="vault-grid">
        {shown.map((d) => (
          <div key={d.id} className="candidate">
            <div className="field-head">
              <strong>{d.title}</strong>
              <span className="badges">
                <span className="badge">{d.document_type}</span>
                <span className="badge badge-info">{
                  d.storage_area === "temporary"
                    ? t.temporary : t.persistent}</span>
                {expiryBadge(d)}
              </span>
            </div>
            <small>{d.current_version?.mime_type} ·
              {d.current_version?.size_bytes} B ·
              v{d.current_version?.version_no}</small>
            <div className="controls">
              <button onClick={() => preview(d)}>{t.preview}</button>
              <button onClick={() => download(d)}>{t.download}</button>
              <button onClick={() => showVersions(d)}>
                {versionsOf === d.id ? t.hideVersions : t.versionHistory}
              </button>
              {role === "admin" &&
                <button onClick={() => remove(d)}>{t.deleteDoc}</button>}
            </div>
            {versionsOf === d.id && <VersionList t={t} versions={versions} />}
          </div>))}
      </div>}
      {view === "list" && <table>
        <thead><tr><th>{t.title}</th><th>{t.documentTypeFilter}</th>
          <th>{t.storageArea}</th><th>SHA-256</th><th /></tr></thead>
        <tbody>
          {shown.map((d) => (
            <tr key={d.id}>
              <td>{d.title}<br /><small>{d.current_version?.mime_type} ·
                {d.current_version?.size_bytes} B · v{d.current_version?.version_no}</small>
                {versionsOf === d.id &&
                  <VersionList t={t} versions={versions} />}</td>
              <td>{d.document_type}</td>
              <td>{d.storage_area === "temporary" ? t.temporary : t.persistent}
                <br />{expiryBadge(d)}</td>
              <td><small>{d.current_version?.sha256.slice(0, 12)}…</small></td>
              <td>
                <button onClick={() => preview(d)}>{t.preview}</button>
                <button onClick={() => download(d)}>{t.download}</button>
                <button onClick={() => showVersions(d)}>
                  {versionsOf === d.id ? t.hideVersions : t.versionHistory}
                </button>
                {role === "admin" &&
                  <button onClick={() => remove(d)}>{t.deleteDoc}</button>}
              </td>
            </tr>))}
        </tbody>
      </table>}
      {previewUrl && (previewMime === "application/pdf"
        ? <iframe title="preview" src={previewUrl} className="preview" />
        : <img alt="preview" src={previewUrl} className="preview" />)}
    </section>
  );
}
