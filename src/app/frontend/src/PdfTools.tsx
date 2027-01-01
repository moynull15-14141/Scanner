import { useCallback, useEffect, useRef, useState } from "react";
import type { PointerEvent as ReactPointerEvent } from "react";
import { api, getCsrf } from "./api";
import type { Strings } from "./i18n";

interface Doc { id: string; title: string; mime_type?: string }
interface Region { x: number; y: number; width: number; height: number;
  page: number | null }

/** A rendered page, kept as a data URL so the viewer and the strip share it. */
interface Rendered { src: string; width: number; height: number }

const OPERATIONS = ["merge", "extract", "reorder", "rotate", "remove",
  "image_to_pdf", "compress", "convert_image", "redact",
  "searchable"] as const;

export default function PdfTools({ t }: { t: Strings }) {
  const [docs, setDocs] = useState<Doc[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [operation, setOperation] = useState<string>("merge");
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const [pendingJob, setPendingJob] = useState("");
  const [savedTitle, setSavedTitle] = useState("");

  // --- the viewer -------------------------------------------------------
  const [viewing, setViewing] = useState("");
  const [pages, setPages] = useState<Rendered[]>([]);
  const [pageNo, setPageNo] = useState(0);
  const [zoom, setZoom] = useState(1);
  const [chosenPages, setChosenPages] = useState<number[]>([]);
  const [regions, setRegions] = useState<Region[]>([]);
  const [drag, setDrag] = useState<{ x: number; y: number;
    w: number; h: number } | null>(null);
  const surface = useRef<HTMLDivElement>(null);

  const refresh = useCallback(async () => {
    const r = await api<{ documents: Doc[] }>("/api/v1/documents");
    setDocs(r.documents);
  }, []);
  useEffect(() => { refresh().catch(() => undefined); }, [refresh]);

  async function upload(file: File) {
    const response = await fetch(
      `/api/v1/documents?filename=${encodeURIComponent(file.name)}` +
      `&title=${encodeURIComponent(file.name)}`,
      { method: "POST", headers: { "x-csrf-token": getCsrf() },
        body: await file.arrayBuffer() });
    if (!response.ok) { setError(t.uploadFailed); return; }
    await refresh();
  }

  /** Render a document's pages once, at a fixed raster scale.
   *
   * The viewer's zoom is applied in CSS over this raster, so changing zoom
   * does not re-run pdf.js: the worker is loaded once per document, not once
   * per click. pdf.js and its worker are still imported lazily here, which
   * is what keeps them out of the initial bundle (F-UX-005).
   */
  async function openViewer(documentId: string) {
    setError(""); setViewing(documentId); setPages([]); setRegions([]);
    setChosenPages([]); setPageNo(0);
    try {
      const response = await fetch(`/api/v1/documents/${documentId}/preview`);
      if (!response.ok) throw new Error(t.pdfOperationFailed);
      const data = await response.arrayBuffer();
      const pdfjs = await import("pdfjs-dist");
      const worker = await import("pdfjs-dist/build/pdf.worker.min.mjs?url");
      pdfjs.GlobalWorkerOptions.workerSrc = worker.default;
      const pdf = await pdfjs.getDocument({ data }).promise;
      const out: Rendered[] = [];
      for (let i = 1; i <= pdf.numPages; i++) {
        const page = await pdf.getPage(i);
        // The raster is 1.5x the page's own points, so a 100% view is
        // sharp and a zoomed view still has pixels to show.
        const viewport = page.getViewport({ scale: 1.5 });
        const canvas = document.createElement("canvas");
        canvas.width = viewport.width; canvas.height = viewport.height;
        await page.render({ canvasContext: canvas.getContext("2d")!,
          viewport }).promise;
        out.push({ src: canvas.toDataURL(),
          width: viewport.width / 1.5, height: viewport.height / 1.5 });
      }
      setPages(out);
    } catch (err) {
      setError(String((err as Error).message));
    }
  }

  // --- drawing a redaction region on the page itself --------------------
  // The numeric boxes this replaced asked for PDF points next to a grey
  // rectangle that was not the page, at a scale that matched nothing. A
  // region is now drawn where it will apply, and converted back to the
  // points the server expects from the page's own dimensions.
  function surfaceRect() {
    return surface.current?.getBoundingClientRect();
  }

  function toPoints(box: { x: number; y: number; w: number; h: number }) {
    const rect = surfaceRect();
    const page = pages[pageNo];
    if (!rect || !page) return null;
    const scale = page.width / rect.width;
    return { x: box.x * scale, y: box.y * scale,
      width: box.w * scale, height: box.h * scale, page: pageNo };
  }

  function onPointerDown(e: ReactPointerEvent) {
    if (operation !== "redact" || !pages[pageNo]) return;
    const rect = surfaceRect();
    if (!rect) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    setDrag({ x: e.clientX - rect.left, y: e.clientY - rect.top, w: 0, h: 0 });
  }

  function onPointerMove(e: ReactPointerEvent) {
    if (!drag) return;
    const rect = surfaceRect();
    if (!rect) return;
    setDrag({ ...drag, w: e.clientX - rect.left - drag.x,
      h: e.clientY - rect.top - drag.y });
  }

  function onPointerUp() {
    if (!drag) return;
    const box = { x: Math.min(drag.x, drag.x + drag.w),
      y: Math.min(drag.y, drag.y + drag.h),
      w: Math.abs(drag.w), h: Math.abs(drag.h) };
    setDrag(null);
    if (box.w < 6 || box.h < 6) return;      // a click, not a rectangle
    const region = toPoints(box);
    if (region) setRegions([...regions, region]);
  }

  async function run() {
    setError(""); setStatus(""); setSavedTitle("");
    try {
      const body = {
        operation, title: `PDF ${operation}`,
        regions: operation === "redact" ? regions : [],
        sources: selected.map((document_id) => ({ document_id,
          pages: chosenPages })) };
      const r = await api<{ id: string }>("/api/v1/pdf/jobs",
        { method: "POST", body: JSON.stringify(body) });
      for (let i = 0; i < 90; i++) {
        const job = await api<{ status: string }>(`/api/v1/jobs/${r.id}`);
        if (job.status === "succeeded") {
          setPendingJob(r.id); setStatus(t.pendingPreviewReady); break; }
        if (["failed", "cancelled"].includes(job.status)) {
          throw new Error(t.pdfOperationFailed); }
        await new Promise((resolve) => setTimeout(resolve, 500));
      }
      await refresh();
    } catch (err) { setError(String((err as Error).message)); }
  }

  const page = pages[pageNo];

  return (
    <section className="card wide">
      <h2>{t.pdfWorkspace}</h2>
      {error && <p className="error" role="alert">{error}</p>}
      {status && <p className="ok" role="status">{status}</p>}
      <p><small>{t.originalUntouched}</small></p>

      <div className="studio">
        {/* --- sources: the originals, never written to ----------------- */}
        <div>
          <h3>{t.originalDocuments}</h3>
          <label>{t.pdfImport}
            <input type="file" accept=".pdf,image/*"
              onChange={async (e) => {
                const file = e.target.files?.[0];
                if (file) await upload(file);
              }} /></label>
          <div className="candidate-list" role="list">
            {docs.map((d) => (
              <div key={d.id} className="candidate" role="listitem"
                draggable
                onDragStart={(e) =>
                  e.dataTransfer.setData("text/plain", d.id)}
                onDragOver={(e) => e.preventDefault()}
                onDrop={(e) => {
                  const from = e.dataTransfer.getData("text/plain");
                  setSelected((prev) => {
                    const next = prev.filter((x) => x !== from);
                    const at = next.indexOf(d.id);
                    next.splice(at < 0 ? next.length : at, 0, from);
                    return next; });
                }}>
                <label>
                  <input type="checkbox" checked={selected.includes(d.id)}
                    onChange={(e) => setSelected(e.target.checked
                      ? [...selected, d.id]
                      : selected.filter((x) => x !== d.id))} /> {d.title}
                </label>
                <button className="link-button"
                  onClick={() => openViewer(d.id)}
                  aria-label={`${t.openInViewer}: ${d.title}`}>
                  {t.openInViewer}</button>
                {selected.includes(d.id) && <div className="controls">
                  {/* Keyboard-accessible ordering, because drag-and-drop
                      alone is not reachable without a pointer (§6). */}
                  <button aria-label={`${t.moveUp}: ${d.title}`}
                    onClick={() => setSelected((prev) => {
                      const at = prev.indexOf(d.id);
                      if (at <= 0) return prev;
                      const next = [...prev];
                      [next[at - 1], next[at]] = [next[at], next[at - 1]];
                      return next; })}>↑</button>
                  <button aria-label={`${t.moveDown}: ${d.title}`}
                    onClick={() => setSelected((prev) => {
                      const at = prev.indexOf(d.id);
                      if (at < 0 || at === prev.length - 1) return prev;
                      const next = [...prev];
                      [next[at], next[at + 1]] = [next[at + 1], next[at]];
                      return next; })}>↓</button>
                  <span className="badge">{selected.indexOf(d.id) + 1}</span>
                </div>}
              </div>))}
          </div>
        </div>

        {/* --- the page itself ------------------------------------------ */}
        <div>
          <div className="controls">
            <button onClick={() => setPageNo(Math.max(0, pageNo - 1))}
              disabled={pageNo <= 0}>{t.prevPage}</button>
            <span className="status">{t.pageOf} {pages.length ? pageNo + 1 : 0}
              {" "}{t.ofPages} {pages.length}</span>
            <button
              onClick={() => setPageNo(Math.min(pages.length - 1, pageNo + 1))}
              disabled={pageNo >= pages.length - 1}>{t.nextPage}</button>
            <button onClick={() => setZoom(Math.max(0.25, zoom - 0.25))}
              disabled={!page} aria-label={t.zoomOut}>−</button>
            <span className="badge">{Math.round(zoom * 100)}%</span>
            <button onClick={() => setZoom(Math.min(4, zoom + 0.25))}
              disabled={!page} aria-label={t.zoomIn}>+</button>
            <button onClick={() => setZoom(1)} disabled={!page}>
              {t.fitPage}</button>
          </div>
          {!page && <p className="muted">{t.noPageLoaded}</p>}
          {page && (
            <div className="page-scroll">
              <div ref={surface} className="page-surface"
                style={{ width: `${page.width * zoom}px` }}
                onPointerDown={onPointerDown}
                onPointerMove={onPointerMove}
                onPointerUp={onPointerUp}>
                <img src={page.src} alt={`${t.pageOf} ${pageNo + 1}`} />
                {/* A region is stored in PDF points; the page is shown at
                    `zoom` pixels per point, so the overlay is the region
                    scaled by zoom and nothing else. */}
                {regions.filter((r) => r.page === null || r.page === pageNo)
                  .map((r, i) => (
                    <div key={i} className="redact-box" style={{
                      left: `${r.x * zoom}px`, top: `${r.y * zoom}px`,
                      width: `${r.width * zoom}px`,
                      height: `${r.height * zoom}px` }} />))}
                {drag && <div className="redact-box drawing" style={{
                  left: `${Math.min(drag.x, drag.x + drag.w)}px`,
                  top: `${Math.min(drag.y, drag.y + drag.h)}px`,
                  width: `${Math.abs(drag.w)}px`,
                  height: `${Math.abs(drag.h)}px` }} />}
              </div>
            </div>)}
          {pages.length > 1 && <>
            <p><small>{t.pageSelectionNote}</small></p>
            <div className="thumb-strip">
              {pages.map((p, i) => (
                <button key={i}
                  className={"thumb" + (chosenPages.includes(i)
                    ? " chosen" : "") + (i === pageNo ? " viewing" : "")}
                  aria-pressed={chosenPages.includes(i)}
                  onClick={() => {
                    setPageNo(i);
                    setChosenPages((prev) => prev.includes(i)
                      ? prev.filter((x) => x !== i) : [...prev, i].sort(
                        (a, b) => a - b));
                  }}>
                  <img src={p.src} alt="" />
                  <span>{i + 1}</span>
                </button>))}
            </div>
          </>}
        </div>

        {/* --- the operation -------------------------------------------- */}
        <div>
          <h3>{t.operation}</h3>
          <label>{t.operation}
            <select value={operation}
              onChange={(e) => setOperation(e.target.value)}>
              {OPERATIONS.map((op) => (
                <option key={op} value={op}>{({
                  merge: t.merge, extract: t.splitExtract,
                  reorder: t.reorder, rotate: t.rotatePages,
                  remove: t.removePages, image_to_pdf: t.imageToPdf,
                  compress: t.compress, convert_image: t.convertImage,
                  redact: t.redactTopRegion,
                  searchable: t.searchableNeedsOcr,
                } as Record<string, string>)[op]}</option>))}
            </select></label>

          <p className="status">{t.selectedPages}: {chosenPages.length
            ? chosenPages.map((p) => p + 1).join(", ") : "—"}</p>
          <button disabled={!chosenPages.length}
            onClick={() => setChosenPages([])}>{t.clearPages}</button>

          {operation === "redact" && <div>
            <p className="warning" role="status">{t.redactionSupport}</p>
            <p><small>{t.dragToRedact}</small></p>
            <h4>{t.redactionRegions} ({regions.length})</h4>
            <div className="candidate-list">
              {regions.map((r, i) => (
                <div key={i} className="candidate">
                  <span>{Math.round(r.width)} × {Math.round(r.height)} pt
                    {" · "}{t.onPage} {r.page === null
                      ? t.allPages : r.page + 1}</span>
                  <button className="link-button" onClick={() =>
                    setRegions(regions.filter((_, j) => j !== i))}>
                    {t.removeRegionBtn}</button>
                </div>))}
            </div>
          </div>}

          <button className="primary inline" onClick={run}
            disabled={!selected.length
              || (operation === "redact" && !regions.length)}>
            {t.runOperation}</button>

          {pendingJob && <div className="candidate">
            <span className="badge badge-warn">{t.temporaryOutput}</span>
            <p className="warning" role="status">{t.pendingOutputNote}</p>
            <a className="button-link"
              href={`/api/v1/pdf/jobs/${pendingJob}/pending-preview`}
              target="_blank" rel="noreferrer">{t.previewPendingOutput}</a>
            <button className="primary inline" onClick={async () => {
              const saved = await api<{ document_id?: string;
                title?: string }>(
                `/api/v1/pdf/jobs/${pendingJob}/confirm`,
                { method: "POST", body: "{}" });
              setPendingJob("");
              setSavedTitle(saved.title || t.saved);
              setStatus(t.saved);
              await refresh();
            }}>{t.confirmSave}</button>
          </div>}

          {savedTitle && <p className="status">
            <span className="badge badge-ok">{t.savedDerivative}</span>
            {" "}{savedTitle}</p>}
        </div>
      </div>
    </section>
  );
}
