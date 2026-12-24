import { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import type { Strings } from "./i18n";

interface Page { id: string; title: string; thumb: string; status: string;
  jobId: string; rotation: number; brightness: number; selected: boolean }
interface Preset { id: string; name: string; settings: Record<string, unknown> }

async function uploadRaw(file: Blob, filename: string, area: string,
                         metadata: object = {}) {
  const params = new URLSearchParams({ filename, title: filename,
    storage_area: area, metadata_json: JSON.stringify(metadata) });
  const res = await fetch(`/api/v1/documents?${params}`, { method: "POST",
    body: file, credentials: "same-origin",
    headers: { "x-csrf-token": sessionStorage.getItem("csrf") || "" } });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.title || `HTTP ${res.status}`);
  return data as { id: string; title: string };
}

async function thumbUrl(id: string) {
  const res = await fetch(`/api/v1/documents/${id}/preview`,
    { credentials: "same-origin" });
  return res.ok ? URL.createObjectURL(await res.blob()) : "";
}

export default function BatchPanel({ t }: { t: Strings }) {
  const [area, setArea] = useState("persistent");
  const [pages, setPages] = useState<Page[]>([]);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const [pdfPages, setPdfPages] = useState<{ n: number; thumb: string;
    selected: boolean }[]>([]);
  const [pdfFile, setPdfFile] = useState<File | null>(null);
  const [pdfDocId, setPdfDocId] = useState("");
  const [regionCount, setRegionCount] = useState(2);
  const [regionPreviews, setRegionPreviews] = useState<string[]>([]);
  const [margin, setMargin] = useState(12);
  const [a4Preview, setA4Preview] = useState("");
  const [presets, setPresets] = useState<Preset[]>([]);
  const [presetName, setPresetName] = useState("");
  const [brightness, setBrightness] = useState(0);

  const loadPresets = useCallback(async () => {
    const r = await api<{ presets: Preset[] }>("/api/v1/scan/presets");
    setPresets(r.presets);
  }, []);
  useEffect(() => { loadPresets().catch(() => undefined); }, [loadPresets]);

  async function processPage(page: Page): Promise<Page> {
    try {
      const detection = await api<{ corners: number[][] | null }>(
        "/api/v1/scan/detect", { method: "POST",
          body: JSON.stringify({ document_id: page.id }) });
      const r = await api<{ jobs: { id: string }[] }>("/api/v1/scan/batch/jobs",
        { method: "POST", body: JSON.stringify({ items: [{
          document_id: page.id, corners: detection.corners,
          rotation: page.rotation, brightness: page.brightness,
          enhance: true }] }) });
      const jobId = r.jobs[0].id;
      for (let i = 0; i < 80; i++) {
        const job = await api<{ status: string; progress: number }>(
          `/api/v1/jobs/${jobId}`);
        if (job.status === "succeeded")
          return { ...page, status: "succeeded", jobId };
        if (job.status === "failed") return { ...page, status: "failed", jobId };
        await new Promise((resolve) => setTimeout(resolve, 350));
      }
      return { ...page, status: "failed", jobId };
    } catch {
      return { ...page, status: "failed" };
    }
  }

  async function importFiles(files: FileList) {
    setError("");
    for (const file of Array.from(files)) {
      try {
        const doc = await uploadRaw(file, file.name, area);
        const page: Page = { id: doc.id, title: doc.title,
          thumb: await thumbUrl(doc.id), status: "processing", jobId: "",
          rotation: 0, brightness, selected: true };
        setPages((p) => [...p, page]);
        const done = await processPage(page);
        setPages((p) => p.map((x) => (x.id === page.id ? done : x)));
      } catch (err) {
        setError(String((err as Error).message));
      }
    }
  }

  async function retry(page: Page) {
    setPages((p) => p.map((x) => x.id === page.id
      ? { ...x, status: "processing" } : x));
    const done = await processPage(page);
    setPages((p) => p.map((x) => (x.id === page.id ? done : x)));
  }

  function move(index: number, delta: number) {
    const next = [...pages];
    const target = index + delta;
    if (target < 0 || target >= next.length) return;
    [next[index], next[target]] = [next[target], next[index]];
    setPages(next);
  }

  async function loadPdf(file: File) {
    setPdfFile(file); setError("");
    // preserve original PDF in vault first, with provenance
    const doc = await uploadRaw(file, file.name, area, { source: "pdf_import" });
    setPdfDocId(doc.id);
    const pdfjs = await import("pdfjs-dist");
    const worker = await import("pdfjs-dist/build/pdf.worker.min.mjs?url");
    pdfjs.GlobalWorkerOptions.workerSrc = worker.default;
    const pdf = await pdfjs.getDocument(
      { data: await file.arrayBuffer() }).promise;
    const thumbs = [];
    for (let n = 1; n <= pdf.numPages; n++) {
      const page = await pdf.getPage(n);
      const viewport = page.getViewport({ scale: 0.35 });
      const canvas = document.createElement("canvas");
      canvas.width = viewport.width; canvas.height = viewport.height;
      await page.render({ canvasContext: canvas.getContext("2d")!,
        viewport }).promise;
      thumbs.push({ n, thumb: canvas.toDataURL(), selected: true });
    }
    setPdfPages(thumbs);
  }

  async function importPdfPages() {
    if (!pdfFile) return;
    const pdfjs = await import("pdfjs-dist");
    const pdf = await pdfjs.getDocument(
      { data: await pdfFile.arrayBuffer() }).promise;
    for (const sel of pdfPages.filter((p) => p.selected)) {
      const page = await pdf.getPage(sel.n);
      const viewport = page.getViewport({ scale: 2 });
      const canvas = document.createElement("canvas");
      canvas.width = viewport.width; canvas.height = viewport.height;
      await page.render({ canvasContext: canvas.getContext("2d")!,
        viewport }).promise;
      const blob = await new Promise<Blob>((resolve) =>
        canvas.toBlob((b) => resolve(b!), "image/png"));
      const doc = await uploadRaw(blob, `${pdfFile.name}-page-${sel.n}.png`,
        area, { source_pdf_document_id: pdfDocId, pdf_page: sel.n });
      const entry: Page = { id: doc.id, title: doc.title,
        thumb: await thumbUrl(doc.id), status: "processing", jobId: "",
        rotation: 0, brightness, selected: true };
      setPages((p) => [...p, entry]);
      const done = await processPage(entry);
      setPages((p) => p.map((x) => (x.id === entry.id ? done : x)));
    }
    setStatus(t.saved);
  }

  async function extractRegions() {
    const source = pages[0];
    if (!source) return;
    const regions = Array.from({ length: regionCount }, (_, i) => {
      const y0 = i / regionCount, y1 = (i + 1) / regionCount;
      return [[0.05, y0 + 0.02], [0.95, y0 + 0.02],
              [0.95, y1 - 0.02], [0.05, y1 - 0.02]];
    });
    const r = await api<{ id: string }>("/api/v1/scan/regions/jobs",
      { method: "POST", body: JSON.stringify(
        { document_id: source.id, regions }) });
    for (let i = 0; i < 80; i++) {
      const job = await api<{ status: string }>(`/api/v1/jobs/${r.id}`);
      if (job.status === "succeeded") break;
      await new Promise((resolve) => setTimeout(resolve, 350));
    }
    const previews = [];
    for (let i = 0; i < regionCount; i++) {
      const res = await fetch(`/api/v1/scan/regions/jobs/${r.id}/preview/${i}`,
        { credentials: "same-origin" });
      if (res.ok) previews.push(URL.createObjectURL(await res.blob()));
    }
    setRegionPreviews(previews);
    await api(`/api/v1/scan/regions/jobs/${r.id}/save`, { method: "POST",
      body: JSON.stringify({ storage_area: area }) });
    setStatus(t.saved);
  }

  async function generateA4() {
    if (pages.length < 1) return;
    const r = await api<{ id: string }>("/api/v1/scan/a4/jobs", { method: "POST",
      body: JSON.stringify({ front_document_id: pages[0].id,
        back_document_id: pages[1]?.id || "", margin_mm: margin }) });
    for (let i = 0; i < 80; i++) {
      const job = await api<{ status: string }>(`/api/v1/jobs/${r.id}`);
      if (job.status === "succeeded") break;
      await new Promise((resolve) => setTimeout(resolve, 350));
    }
    const res = await fetch(`/api/v1/scan/a4/jobs/${r.id}/preview`,
      { credentials: "same-origin" });
    if (res.ok) setA4Preview(URL.createObjectURL(await res.blob()));
  }

  async function exportPdf() {
    const ids = pages.filter((p) => p.selected).map((p) => p.id);
    const doc = await api<{ id: string }>("/api/v1/scan/export-pdf",
      { method: "POST", body: JSON.stringify(
        { document_ids: ids, storage_area: area, title: "Batch scan export" }) });
    setStatus(`${t.saved}: ${doc.id.slice(0, 8)}`);
  }

  return (
    <section className="card wide">
      <h2>{t.batchStudio}</h2>
      {error && <p className="error">{error}</p>}
      {status && <p className="ok">{status}</p>}
      <label>{t.storageArea}
        <select value={area} onChange={(e) => setArea(e.target.value)}>
          <option value="persistent">{t.persistent}</option>
          <option value="temporary">{t.temporary}</option>
        </select></label>
      <label>{t.brightness} ({brightness})
        <input type="range" min={-100} max={100} value={brightness}
          onChange={(e) => setBrightness(Number(e.target.value))} /></label>
      <label>{t.multiImport}
        <input type="file" accept=".jpg,.jpeg,.png" multiple
          onChange={(e) => e.target.files && importFiles(e.target.files)} /></label>

      <h3>{t.pages} ({pages.length})</h3>
      <div className="thumb-grid">
        {pages.map((page, i) => (
          <div key={page.id} className="thumb">
            <img alt={page.title} src={page.thumb}
              style={{ transform: `rotate(${page.rotation}deg)` }} />
            <small>{page.title}<br />{t.status}: {page.status}</small>
            <label><input type="checkbox" checked={page.selected}
              onChange={(e) => setPages(pages.map((x) => x.id === page.id
                ? { ...x, selected: e.target.checked } : x))} />
              {t.selected}</label>
            <div className="controls">
              <button onClick={() => move(i, -1)}>{t.moveUp}</button>
              <button onClick={() => move(i, 1)}>{t.moveDown}</button>
              <button onClick={() => setPages(pages.map((x) => x.id === page.id
                ? { ...x, rotation: (x.rotation + 90) % 360 } : x))}>
                {t.rotate}</button>
              {page.status === "failed" &&
                <button onClick={() => retry(page)}>{t.retry}</button>}
              <button onClick={() => setPages(pages.filter(
                (x) => x.id !== page.id))}>{t.remove}</button>
            </div>
          </div>))}
      </div>
      {pages.length > 0 &&
        <button className="primary inline" onClick={exportPdf}>{t.exportPdf}</button>}

      <h3>{t.pdfImport}</h3>
      <input type="file" accept=".pdf"
        onChange={(e) => e.target.files?.[0] && loadPdf(e.target.files[0])} />
      {pdfPages.length > 0 && <>
        <p>{t.selectPages}</p>
        <div className="thumb-grid">
          {pdfPages.map((p) => (
            <label key={p.n} className="thumb">
              <img alt={`page ${p.n}`} src={p.thumb} />
              <input type="checkbox" checked={p.selected}
                onChange={(e) => setPdfPages(pdfPages.map((x) => x.n === p.n
                  ? { ...x, selected: e.target.checked } : x))} /> {p.n}
            </label>))}
        </div>
        <button onClick={importPdfPages}>{t.importSelected}</button>
      </>}

      <h3>{t.regions}</h3>
      <label>{t.addRegion}: {regionCount}
        <input type="range" min={1} max={6} value={regionCount}
          onChange={(e) => setRegionCount(Number(e.target.value))} /></label>
      <button onClick={extractRegions} disabled={!pages.length}>
        {t.extractRegions}</button>
      <div className="thumb-grid">
        {regionPreviews.map((url, i) => (
          <img key={i} alt={`region ${i + 1}`} src={url} className="preview" />))}
      </div>

      <h3>{t.frontBack}</h3>
      <p><small>{t.front}: {pages[0]?.title || "—"} · {t.back}: {pages[1]?.title || "—"}</small></p>
      <label>{t.marginMm}
        <input type="number" min={0} max={40} value={margin}
          onChange={(e) => setMargin(Number(e.target.value))} /></label>
      <button onClick={generateA4} disabled={!pages.length}>{t.generateA4}</button>
      {a4Preview && <img alt="A4 layout" src={a4Preview} className="preview" />}

      <h3>{t.presets}</h3>
      <label>{t.presetName}<input value={presetName}
        onChange={(e) => setPresetName(e.target.value)} /></label>
      <button onClick={async () => {
        await api("/api/v1/scan/presets", { method: "POST",
          body: JSON.stringify({ name: presetName || "Preset",
            settings: { brightness, enhance: true } }) });
        await loadPresets();
      }}>{t.savePreset}</button>
      {presets.map((p) => (
        <div key={p.id}>{p.name}
          <button onClick={() => setBrightness(
            Number(p.settings.brightness || 0))}>{t.apply}</button></div>))}
    </section>
  );
}
