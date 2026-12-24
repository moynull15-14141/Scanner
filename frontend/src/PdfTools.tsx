import { useEffect, useRef, useState } from "react";
import { api, getCsrf } from "./api";
import type { Strings } from "./i18n";

interface Doc { id: string; title: string; mime_type?: string }

export default function PdfTools({ t }: { t: Strings }) {
  const [docs, setDocs] = useState<Doc[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [operation, setOperation] = useState("merge");
  const [pageSpec, setPageSpec] = useState("");
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const [thumbs, setThumbs] = useState<string[]>([]);
  const fileRef = useRef<HTMLInputElement>(null);

  async function refresh() {
    const r = await api<{ documents: Doc[] }>("/api/v1/documents");
    setDocs(r.documents);
  }
  useEffect(() => { refresh().catch(() => undefined); }, []);

  async function upload(file: File) {
    const response = await fetch(
      `/api/v1/documents?filename=${encodeURIComponent(file.name)}` +
      `&title=${encodeURIComponent(file.name)}`,
      { method: "POST", headers: { "x-csrf-token": getCsrf() },
        body: await file.arrayBuffer() });
    if (!response.ok) throw new Error("Upload failed");
    await refresh();
  }

  async function preview(documentId: string) {
    const response = await fetch(`/api/v1/documents/${documentId}/preview`);
    const data = await response.arrayBuffer();
    const pdfjs = await import("pdfjs-dist");
    const worker = await import("pdfjs-dist/build/pdf.worker.min.mjs?url");
    pdfjs.GlobalWorkerOptions.workerSrc = worker.default;
    const pdf = await pdfjs.getDocument({ data }).promise;
    const images: string[] = [];
    for (let i = 1; i <= Math.min(pdf.numPages, 12); i++) {
      const page = await pdf.getPage(i);
      const viewport = page.getViewport({ scale: 0.35 });
      const canvas = document.createElement("canvas");
      canvas.width = viewport.width; canvas.height = viewport.height;
      await page.render({ canvasContext: canvas.getContext("2d")!,
        viewport }).promise;
      images.push(canvas.toDataURL());
    }
    setThumbs(images);
  }

  async function run() {
    setError(""); setStatus("");
    try {
      const pages = pageSpec.split(",").map((p) => parseInt(p.trim()) - 1)
        .filter((p) => !Number.isNaN(p));
      const r = await api<{ id: string }>("/api/v1/pdf/jobs",
        { method: "POST", body: JSON.stringify({
          operation, title: `PDF ${operation}`,
          regions: operation === "redact"
            ? [{ x: 0, y: 0, width: 2000, height: 300 }] : [],
          sources: selected.map((document_id) => ({ document_id, pages })) }) });
      for (let i = 0; i < 60; i++) {
        const job = await api<{ status: string }>(`/api/v1/jobs/${r.id}`);
        if (job.status === "succeeded") { setStatus(t.saved); break; }
        if (job.status === "failed") throw new Error("PDF operation failed");
        await new Promise((resolve) => setTimeout(resolve, 500));
      }
      await refresh();
    } catch (err) { setError(String((err as Error).message)); }
  }

  return (
    <section className="card">
      <h2>{t.pdfWorkspace}</h2>
      {error && <p className="error">{error}</p>}
      {status && <p className="ok">{status}</p>}
      <input ref={fileRef} type="file" accept=".pdf,image/*"
        onChange={async (e) => {
          const file = e.target.files?.[0];
          if (file) await upload(file);
        }} />
      <div className="candidate-list">
        {docs.map((d) => (
          <label key={d.id} className="candidate">
            <span><input type="checkbox" checked={selected.includes(d.id)}
              onChange={(e) => setSelected(e.target.checked
                ? [...selected, d.id]
                : selected.filter((x) => x !== d.id))} /> {d.title}</span>
            <button onClick={() => preview(d.id)}>{t.preview}</button>
          </label>))}
      </div>
      {thumbs.length > 0 && <div>
        <h4>{t.pdfPages} ({thumbs.length})</h4>
        {thumbs.map((src, i) => <img key={i} src={src}
          alt={`page ${i + 1}`} title={`Select page ${i + 1}`}
          onClick={() => setPageSpec(pageSpec
            ? `${pageSpec},${i + 1}` : `${i + 1}`)}
          style={{ margin: 4, border: "1px solid #334155", cursor: "pointer",
            width: 180 }} />)}
      </div>}
      <label>Operation
        <select value={operation} onChange={(e) => setOperation(e.target.value)}>
          <option value="merge">{t.merge}</option>
          <option value="extract">{t.splitExtract}</option>
          <option value="reorder">Reorder</option>
          <option value="rotate">{t.rotatePages}</option>
          <option value="remove">{t.removePages}</option>
          <option value="image_to_pdf">{t.imageToPdf}</option>
          <option value="compress">Compress</option>
          <option value="convert_image">Convert image</option>
          <option value="redact">Redact top region</option>
          <option value="searchable">Searchable (needs OCR result)</option>
        </select></label>
      <label>{t.pdfPages} (1,3)<input value={pageSpec}
        onChange={(e) => setPageSpec(e.target.value)} /></label>
      <button className="primary inline" onClick={run}>{t.runOperation}</button>
    </section>
  );
}
