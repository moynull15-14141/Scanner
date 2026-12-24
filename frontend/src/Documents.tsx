import { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import type { Strings } from "./i18n";

interface DocVersion { mime_type: string; size_bytes: number; sha256: string;
  page_count: number | null; version_no: number }
interface Doc { id: string; title: string; document_type: string;
  storage_area: string; current_version: DocVersion | null }

export default function Documents({ t, role }: { t: Strings; role: string }) {
  const [docs, setDocs] = useState<Doc[]>([]);
  const [search, setSearch] = useState("");
  const [area, setArea] = useState("persistent");
  const [title, setTitle] = useState("");
  const [error, setError] = useState("");
  const [previewUrl, setPreviewUrl] = useState("");
  const [previewMime, setPreviewMime] = useState("");

  const load = useCallback(async () => {
    const r = await api<{ documents: Doc[] }>(
      `/api/v1/documents?search=${encodeURIComponent(search)}`);
    setDocs(r.documents);
  }, [search]);
  useEffect(() => { load().catch((e) => setError(String(e.message || e))); }, [load]);

  async function upload(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault(); setError("");
    const formEl = e.currentTarget;
    const fileInput = formEl.elements.namedItem("file") as HTMLInputElement;
    if (!fileInput.files?.length) return;
    const body = new FormData();
    body.append("file", fileInput.files[0]);
    body.append("title", title);
    body.append("storage_area", area);
    try {
      const csrf = document.cookie; // csrf sent via api helper header below
      void csrf;
      const res = await fetch("/api/v1/documents", { method: "POST", body,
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
      <label>{t.search}<input value={search}
        onChange={(e) => setSearch(e.target.value)} /></label>
      {docs.length === 0 && <p>{t.noDocuments}</p>}
      <table>
        <thead><tr><th>{t.title}</th><th>{t.storageArea}</th><th>SHA-256</th><th /></tr></thead>
        <tbody>
          {docs.map((d) => (
            <tr key={d.id}>
              <td>{d.title}<br /><small>{d.current_version?.mime_type} ·
                {d.current_version?.size_bytes} B · v{d.current_version?.version_no}</small></td>
              <td>{d.storage_area === "temporary" ? t.temporary : t.persistent}</td>
              <td><small>{d.current_version?.sha256.slice(0, 12)}…</small></td>
              <td>
                <button onClick={() => preview(d)}>{t.preview}</button>
                <button onClick={() => download(d)}>{t.download}</button>
                {role === "admin" &&
                  <button onClick={() => remove(d)}>{t.deleteDoc}</button>}
              </td>
            </tr>))}
        </tbody>
      </table>
      {previewUrl && (previewMime === "application/pdf"
        ? <iframe title="preview" src={previewUrl} className="preview" />
        : <img alt="preview" src={previewUrl} className="preview" />)}
    </section>
  );
}
