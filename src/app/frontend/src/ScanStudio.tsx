import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";
import BatchPanel from "./BatchPanel";
import type { Strings } from "./i18n";

type Corner = [number, number];
interface Settings { corners: Corner[]; rotation: number; brightness: number;
  contrast: number; grayscale: boolean; enhance: boolean; deskew: boolean }
/** Where an import came from. The server refuses anything else. */
type ImportSource = "file_picker" | "drag_drop" | "clipboard";

/** An image staged for review. Nothing here has reached the server. */
interface PendingImport {
  key: string; file: File; source: ImportSource; url: string;
}

const DEFAULT: Settings = { corners: [[0.08, 0.08], [0.92, 0.08], [0.92, 0.92],
  [0.08, 0.92]], rotation: 0, brightness: 0, contrast: 0, grayscale: false,
  enhance: true, deskew: false };

export default function ScanStudio({ t }: { t: Strings }) {
  const [docId, setDocId] = useState("");
  const [area, setArea] = useState("persistent");
  const [originalUrl, setOriginalUrl] = useState("");
  const [processedUrl, setProcessedUrl] = useState("");
  const [jobId, setJobId] = useState("");
  const [settings, setSettings] = useState<Settings>(DEFAULT);
  const [history, setHistory] = useState<Settings[]>([]);
  const [warnings, setWarnings] = useState<string[]>([]);
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const [zoom, setZoom] = useState(1);
  const [vaultDocs, setVaultDocs] = useState<{ id: string; title: string }[]>([]);
  const [pending, setPending] = useState<PendingImport[]>([]);
  const imgWrap = useRef<HTMLDivElement>(null);
  const dragIdx = useRef<number | null>(null);

  const pushHistory = useCallback((next: Settings) => {
    setHistory((h) => [...h.slice(-19), settings]);
    setSettings(next);
  }, [settings]);

  const loadVault = useCallback(async () => {
    const r = await api<{ documents: { id: string; title: string;
      current_version: { mime_type: string } | null }[] }>("/api/v1/documents");
    setVaultDocs(r.documents.filter(
      (d) => d.current_version?.mime_type.startsWith("image/")));
  }, []);
  useEffect(() => { loadVault().catch(() => undefined); }, [loadVault]);

  /**
   * Import one file, recording where it came from (REC-08 section 9).
   *
   * The source was previously not recorded at all: a document that arrived
   * from a file picker, a drag-and-drop or the clipboard looked identical
   * afterwards, and the clipboard supplies no filename to guess from. The
   * server refuses a source it does not recognise and stamps the arrival
   * time, the actor and review_status itself, so this cannot claim the
   * import was scanned or reviewed.
   */
  async function importFile(file: File, source: ImportSource) {
    setError("");
    const params = new URLSearchParams({
      filename: file.name, title: file.name, storage_area: area,
      metadata_json: JSON.stringify({
        source, original_filename: file.name,
        byte_size: String(file.size), mime_type: file.type }) });
    const res = await fetch(`/api/v1/documents?${params}`, { method: "POST",
      body: file, credentials: "same-origin",
      headers: { "x-csrf-token": sessionStorage.getItem("csrf") || "" } });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) { setError(data.title || `HTTP ${res.status}`); return; }
    await selectDocument(data.id);
    await loadVault();
  }

  async function selectDocument(id: string) {
    setDocId(id); setProcessedUrl(""); setJobId(""); setStatus("");
    const res = await fetch(`/api/v1/documents/${id}/preview`,
      { credentials: "same-origin" });
    if (res.ok) setOriginalUrl(URL.createObjectURL(await res.blob()));
    await detect(id);
  }

  async function detect(id = docId) {
    if (!id) return;
    const r = await api<{ detected: boolean; corners: Corner[] | null;
      warnings: string[] }>("/api/v1/scan/detect", { method: "POST",
      body: JSON.stringify({ document_id: id }) });
    setWarnings(r.warnings);
    setStatus(r.detected ? t.detected : t.notDetected);
    if (r.corners) pushHistory({ ...settings, corners: r.corners });
  }

  async function processImage() {
    if (!docId) return;
    setStatus(t.processing); setError("");
    const r = await api<{ id: string }>("/api/v1/scan/jobs", { method: "POST",
      body: JSON.stringify({ document_id: docId, ...settings }) });
    setJobId(r.id);
    for (let i = 0; i < 60; i++) {
      const job = await api<{ status: string }>(`/api/v1/jobs/${r.id}`);
      if (job.status === "succeeded") break;
      if (job.status === "failed") { setError("Processing failed"); return; }
      await new Promise((resolve) => setTimeout(resolve, 400));
    }
    const res = await fetch(`/api/v1/scan/jobs/${r.id}/preview`,
      { credentials: "same-origin" });
    if (res.ok) setProcessedUrl(URL.createObjectURL(await res.blob()));
    setStatus("");
  }

  async function save() {
    if (!jobId) return;
    await api(`/api/v1/scan/jobs/${jobId}/save`, { method: "POST",
      body: JSON.stringify({ storage_area: area }) });
    setStatus(t.saved);
    await loadVault();
  }

  function exportImage() {
    if (!processedUrl) return;
    const a = document.createElement("a");
    a.href = processedUrl; a.download = "scan-corrected.png"; a.click();
  }

  function onCornerMove(e: React.PointerEvent) {
    if (dragIdx.current === null || !imgWrap.current) return;
    const rect = imgWrap.current.getBoundingClientRect();
    const x = Math.min(1, Math.max(0, (e.clientX - rect.left) / rect.width));
    const y = Math.min(1, Math.max(0, (e.clientY - rect.top) / rect.height));
    const corners = settings.corners.map(
      (c, i) => (i === dragIdx.current ? [x, y] as Corner : c));
    setSettings({ ...settings, corners });
  }

  /**
   * Clipboard acquisition (F-INT-001, section 9).
   *
   * What was here listened for paste on `window`, for the whole life of the
   * application, and uploaded every image it saw the instant it saw it.
   * Three things were wrong with that and all three are fixed below.
   *
   * It was not scoped: the listener was live whatever workspace was open,
   * so a paste meant for a text box in another workspace uploaded a
   * document. It had no preview: section 9 requires the operator to see
   * what will be saved before it is saved, and this saved first. And the
   * effect had no dependency array, so it was torn down and re-attached on
   * every render -- harmless here, but it is why the listener could not
   * safely close over anything.
   *
   * Now: a paste inside this workspace, or the explicit button, stages the
   * image and shows it. Nothing reaches the server until the operator says
   * so. There is no background monitoring of the clipboard: the clipboard
   * is read inside a user gesture and at no other time.
   */
  const stage = useCallback((files: File[], source: ImportSource) => {
    const images = files.filter((f) => f.type.startsWith("image/"));
    if (!images.length) {
      setError(t.clipboardNoImage);
      return;
    }
    setPending((previous) => [
      ...previous,
      ...images.map((file) => ({
        file, source, url: URL.createObjectURL(file),
        key: `${file.name}-${file.size}-${Math.random().toString(36).slice(2)}`,
      })),
    ]);
    setError("");
  }, [t.clipboardNoImage]);

  const onStudioPaste = (e: React.ClipboardEvent) => {
    // Every pasted image, not only the first: a clipboard can carry more
    // than one page and dropping the rest without a word is data loss.
    const files = Array.from(e.clipboardData?.items || [])
      .filter((i) => i.kind === "file" && i.type.startsWith("image/"))
      .map((i) => i.getAsFile())
      .filter((f): f is File => f !== null);
    if (!files.length) return;  // plain text paste: not ours, leave it alone
    e.preventDefault();
    stage(files, "clipboard");
  };

  /** The explicit control section 9 asks for. Reads the clipboard once,
   *  inside the click, and never otherwise. */
  async function pasteFromClipboard() {
    setError("");
    try {
      const items = await navigator.clipboard.read();
      const files: File[] = [];
      for (const item of items) {
        const type = item.types.find((x) => x.startsWith("image/"));
        if (!type) continue;
        const blob = await item.getType(type);
        files.push(new File([blob],
          `clipboard-${new Date().toISOString().slice(0, 19)
            .replace(/[:T]/g, "")}.${type.split("/")[1] || "png"}`,
          { type }));
      }
      if (!files.length) { setError(t.clipboardNoImage); return; }
      stage(files, "clipboard");
    } catch {
      // Permission refused, or a browser without the async clipboard API.
      // Ctrl+V into this workspace still works, so say that rather than
      // failing silently.
      setError(t.clipboardBlocked);
    }
  }

  const discardPending = (key: string) => setPending((previous) => {
    const row = previous.find((p) => p.key === key);
    if (row) URL.revokeObjectURL(row.url);
    return previous.filter((p) => p.key !== key);
  });

  const importPending = async (key: string) => {
    const row = pending.find((p) => p.key === key);
    if (!row) return;
    await importFile(row.file, row.source);
    discardPending(key);
  };

  return (<>
    <section className="card wide" onPaste={onStudioPaste}>
      <h2>{t.scanStudio}</h2>
      {error && <p className="error">{error}</p>}
      {status && <p className="ok">{status}</p>}
      <label>{t.storageArea}
        <select value={area} onChange={(e) => setArea(e.target.value)}>
          <option value="persistent">{t.persistent}</option>
          <option value="temporary">{t.temporary}</option>
        </select></label>
      <div className="dropzone"
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => { e.preventDefault();
          stage(Array.from(e.dataTransfer.files), "drag_drop"); }}>
        <p>{t.dropHere}</p>
        <button type="button" className="btn-sm"
          onClick={() => void pasteFromClipboard()}>
          {t.pasteFromClipboard}</button>
        <input type="file" accept=".jpg,.jpeg,.png"
          onChange={(e) => {
            stage(Array.from(e.target.files || []), "file_picker");
            e.target.value = ""; }} />
      </div>
      {pending.length > 0 && <div className="panel">
        <h3>{t.pendingImport}</h3>
        <p className="tagline">{t.pendingImportHelp}</p>
        <div className="thumb-grid">
          {pending.map((p) => <div className="thumb" key={p.key}>
            <img alt={p.file.name} src={p.url} />
            <p className="tagline">{p.file.name}{" \u00b7 "}
              {Math.round(p.file.size / 1024)} kB{" \u00b7 "}
              {t[`source_${p.source}` as keyof Strings]}</p>
            <div className="btn-group">
              <button className="primary btn-sm"
                onClick={() => void importPending(p.key)}>{t.importImage}</button>
              <button className="btn-sm btn-danger"
                onClick={() => discardPending(p.key)}>{t.cancel}</button>
            </div>
          </div>)}
        </div>
      </div>}

      <label>{t.fromVault}
        <select value={docId} onChange={(e) => selectDocument(e.target.value)}>
          <option value="">{t.chooseVaultImage}</option>
          {vaultDocs.map((d) => <option key={d.id} value={d.id}>{d.title}</option>)}
        </select></label>

      {originalUrl && <>
        <div className="scan-grid">
          <div>
            <h3>{t.original}</h3>
            <div ref={imgWrap} className="corner-wrap"
              onPointerMove={onCornerMove}
              onPointerUp={() => { dragIdx.current = null; }}>
              <img alt={t.original} src={originalUrl}
                style={{ transform: `scale(${zoom})` }} />
              <svg viewBox="0 0 100 100" preserveAspectRatio="none">
                <polygon points={settings.corners
                  .map(([x, y]) => `${x * 100},${y * 100}`).join(" ")} />
              </svg>
              {settings.corners.map(([x, y], i) => (
                <button key={i} className="corner" aria-label={`corner-${i}`}
                  style={{ left: `${x * 100}%`, top: `${y * 100}%` }}
                  onPointerDown={() => { dragIdx.current = i;
                    setHistory((h) => [...h, settings]); }} />))}
            </div>
            <p><small>{t.manualCorners}</small></p>
          </div>
          <div>
            <h3>{t.processed}</h3>
            {processedUrl
              ? <img alt={t.processed} src={processedUrl} className="preview"
                  style={{ transform: `scale(${zoom})` }} />
              : <p>—</p>}
          </div>
        </div>
        {warnings.length > 0 && <p className="warning">
          {t.warnings}: {warnings.join(", ")}</p>}
        <div className="controls">
          <button onClick={() => detect()}>{t.detect}</button>
          <button onClick={() => pushHistory({ ...settings,
            rotation: (settings.rotation + 90) % 360 })}>{t.rotate}</button>
          <button onClick={() => setZoom(Math.min(3, zoom + 0.25))}>{t.zoomIn}</button>
          <button onClick={() => setZoom(Math.max(0.5, zoom - 0.25))}>{t.zoomOut}</button>
          <button onClick={() => { const prev = history[history.length - 1];
            if (prev) { setSettings(prev); setHistory(history.slice(0, -1)); } }}>
            {t.undo}</button>
          <button onClick={() => pushHistory(DEFAULT)}>{t.reset}</button>
        </div>
        <label>{t.brightness} ({settings.brightness})
          <input type="range" min={-100} max={100} value={settings.brightness}
            onChange={(e) => setSettings({ ...settings,
              brightness: Number(e.target.value) })} /></label>
        <label>{t.contrast} ({settings.contrast})
          <input type="range" min={-90} max={90} value={settings.contrast}
            onChange={(e) => setSettings({ ...settings,
              contrast: Number(e.target.value) })} /></label>
        <label><input type="checkbox" checked={settings.grayscale}
          onChange={(e) => setSettings({ ...settings,
            grayscale: e.target.checked })} /> {t.grayscale}</label>
        <label><input type="checkbox" checked={settings.enhance}
          onChange={(e) => setSettings({ ...settings,
            enhance: e.target.checked })} /> {t.enhance}</label>
        <label><input type="checkbox" checked={settings.deskew}
          onChange={(e) => setSettings({ ...settings,
            deskew: e.target.checked })} /> {t.deskew}</label>
        <div className="controls">
          <button className="primary inline" onClick={processImage}>{t.process}</button>
          <button onClick={save} disabled={!processedUrl}>{t.saveCorrected}</button>
          <button onClick={exportImage} disabled={!processedUrl}>{t.exportImage}</button>
        </div>
      </>}
    </section>
    <BatchPanel t={t} />
    </>);
}
