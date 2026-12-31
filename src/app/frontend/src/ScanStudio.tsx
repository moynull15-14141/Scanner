import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";
import BatchPanel from "./BatchPanel";
import type { Strings } from "./i18n";

type Corner = [number, number];
interface Settings { corners: Corner[]; rotation: number; brightness: number;
  contrast: number; grayscale: boolean; enhance: boolean; deskew: boolean }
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

  async function importFile(file: File) {
    setError("");
    const params = new URLSearchParams({ filename: file.name,
      title: file.name, storage_area: area });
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

  useEffect(() => {
    const onPaste = (e: ClipboardEvent) => {
      // Every pasted image, not only the first: a clipboard can carry more
      // than one page and dropping the rest without a word is data loss.
      const files = Array.from(e.clipboardData?.items || [])
        .filter((i) => i.type.startsWith("image/"))
        .map((i) => i.getAsFile())
        .filter((f): f is File => f !== null);
      files.forEach((file) => importFile(file));
    };
    window.addEventListener("paste", onPaste);
    return () => window.removeEventListener("paste", onPaste);
  });

  return (<>
    <section className="card wide">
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
          const f = e.dataTransfer.files[0]; if (f) importFile(f); }}>
        <p>{t.dropHere}</p>
        <input type="file" accept=".jpg,.jpeg,.png"
          onChange={(e) => { const f = e.target.files?.[0];
            if (f) importFile(f); }} />
      </div>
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
