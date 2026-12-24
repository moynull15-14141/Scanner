import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";
import ExtractionPanel from "./ExtractionPanel";
import IdentityPanel from "./IdentityPanel";
import type { Strings } from "./i18n";

interface Doc { id: string; title: string; storage_area: string;
  current_version: { id: string; mime_type: string } | null }
interface Version { id: string; version_no: number; operation: string;
  mime_type: string }
interface Word { text: string; confidence: number; x: number; y: number;
  width: number; height: number }
interface Result { id: string; document_id: string; version_id: string;
  language: string; engine_version: string; mean_confidence: number;
  raw_text: string; words: Word[]; corrected_text: string | null }

export default function OcrStudio({ t }: { t: Strings }) {
  const [docs, setDocs] = useState<Doc[]>([]);
  const [docId, setDocId] = useState("");
  const [versions, setVersions] = useState<Version[]>([]);
  const [versionId, setVersionId] = useState("");
  const [language, setLanguage] = useState("ben+eng");
  const [area, setArea] = useState("persistent");
  const [job, setJob] = useState<{ id: string; status: string;
    progress: number } | null>(null);
  const [result, setResult] = useState<Result | null>(null);
  const [edited, setEdited] = useState("");
  const [history, setHistory] = useState<string[]>([]);
  const [search, setSearch] = useState("");
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const [sourceUrl, setSourceUrl] = useState("");
  const [imgSize, setImgSize] = useState({ w: 1, h: 1 });
  const [highlight, setHighlight] = useState<Word | null>(null);
  const poll = useRef<number>(0);

  const loadDocs = useCallback(async () => {
    const r = await api<{ documents: Doc[] }>("/api/v1/documents");
    setDocs(r.documents.filter((d) =>
      d.current_version?.mime_type.startsWith("image/")));
  }, []);
  useEffect(() => { loadDocs().catch(() => undefined); }, [loadDocs]);

  async function chooseDoc(id: string) {
    setDocId(id); setResult(null);
    const r = await api<{ versions: Version[] }>(
      `/api/v1/documents/${id}/versions`);
    const images = r.versions.filter((v) => v.mime_type.startsWith("image/"));
    setVersions(images);
    setVersionId(images[images.length - 1]?.id || "");
  }

  async function upload(file: File) {
    const params = new URLSearchParams({ filename: file.name, title: file.name,
      storage_area: area });
    const res = await fetch(`/api/v1/documents?${params}`, { method: "POST",
      body: file, credentials: "same-origin",
      headers: { "x-csrf-token": sessionStorage.getItem("csrf") || "" } });
    const doc = await res.json();
    if (!res.ok) { setError(doc.title || "Upload failed"); return; }
    await loadDocs();
    await chooseDoc(doc.id);
  }

  async function loadResult(jobId: string) {
    const list = await api<{ results: { id: string; job_id: string }[] }>(
      "/api/v1/ocr/results");
    const found = list.results.find((r) => r.job_id === jobId);
    if (!found) return;
    const full = await api<Result>(`/api/v1/ocr/results/${found.id}`);
    setResult(full);
    setEdited(full.corrected_text ?? full.raw_text);
    setHistory([]);
    const res = await fetch(
      `/api/v1/documents/${full.document_id}/preview?version_id=${full.version_id}`,
      { credentials: "same-origin" });
    if (res.ok) setSourceUrl(URL.createObjectURL(await res.blob()));
  }

  async function runOcr() {
    setError(""); setResult(null);
    try {
      const r = await api<{ id: string }>("/api/v1/ocr/jobs", { method: "POST",
        body: JSON.stringify({ document_id: docId, version_id: versionId,
          language }) });
      setJob({ id: r.id, status: "queued", progress: 0 });
      window.clearInterval(poll.current);
      poll.current = window.setInterval(async () => {
        const j = await api<{ id: string; status: string; progress: number }>(
          `/api/v1/jobs/${r.id}`);
        setJob(j);
        if (j.status === "succeeded") {
          window.clearInterval(poll.current);
          await loadResult(r.id);
        } else if (["failed", "cancelled"].includes(j.status)) {
          window.clearInterval(poll.current);
        }
      }, 600);
    } catch (err) {
      setError(String((err as Error).message));
    }
  }

  function editText(value: string) {
    setHistory([...history.slice(-30), edited]);
    setEdited(value);
  }

  const matches = search
    ? edited.toLowerCase().split(search.toLowerCase()).length - 1 : 0;

  return (
    <section className="card wide">
      <h2>{t.ocrStudio}</h2>
      {error && <p className="error">{error}</p>}
      {status && <p className="ok">{status}</p>}
      <label>{t.storageArea}
        <select value={area} onChange={(e) => setArea(e.target.value)}>
          <option value="persistent">{t.persistent}</option>
          <option value="temporary">{t.temporary}</option>
        </select></label>
      <label>{t.upload}
        <input type="file" accept=".jpg,.jpeg,.png"
          onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])} /></label>
      <label>{t.chooseDocument}
        <select value={docId} onChange={(e) => chooseDoc(e.target.value)}>
          <option value="">—</option>
          {docs.map((d) => <option key={d.id} value={d.id}>{d.title}</option>)}
        </select></label>
      <label>{t.version}
        <select value={versionId} onChange={(e) => setVersionId(e.target.value)}>
          {versions.map((v) => (
            <option key={v.id} value={v.id}>
              v{v.version_no} · {v.operation}</option>))}
        </select></label>
      <label>{t.ocrLanguage}
        <select value={language} onChange={(e) => setLanguage(e.target.value)}>
          <option value="ben+eng">{t.mixed}</option>
          <option value="eng">{t.engLang}</option>
          <option value="ben">{t.benLang}</option>
        </select></label>
      <div className="controls">
        <button className="primary inline" onClick={runOcr} disabled={!docId}>
          {t.runOcr}</button>
        {job && ["queued", "running"].includes(job.status) && <>
          <span>{t.ocrRunning}: {job.progress}%</span>
          <button onClick={async () => {
            await api(`/api/v1/jobs/${job.id}/cancel`, { method: "POST" });
          }}>{t.cancelJob}</button></>}
        {job && ["failed", "cancelled"].includes(job.status) &&
          <button onClick={runOcr}>{t.retryJob}</button>}
      </div>

      {result && (
        <div className="ocr-grid">
          <div>
            <h3>{t.sourceDocument}</h3>
            <div className="corner-wrap">
              <img alt={t.sourceDocument} src={sourceUrl}
                onLoad={(e) => setImgSize({
                  w: e.currentTarget.naturalWidth,
                  h: e.currentTarget.naturalHeight })} />
              {highlight && <div className="word-box" style={{
                left: `${highlight.x / imgSize.w * 100}%`,
                top: `${highlight.y / imgSize.h * 100}%`,
                width: `${highlight.width / imgSize.w * 100}%`,
                height: `${highlight.height / imgSize.h * 100}%` }} />}
            </div>
            <p><small>{result.engine_version} · {result.language} ·
              {t.confidence}: {result.mean_confidence}%</small></p>
            <p><small>{t.lowConfidence}</small></p>
            <div className="word-list">
              {result.words.map((w, i) => (
                <button key={i} className={w.confidence < 60 ? "low-conf" : ""}
                  title={`${t.confidence}: ${w.confidence}%`}
                  onClick={() => setHighlight(w)}>{w.text}</button>))}
            </div>
          </div>
          <div>
            <h3>{t.rawText}</h3>
            <textarea readOnly rows={8} value={result.raw_text} />
            <h3>{t.correctedText}</h3>
            <label>{t.searchText} ({matches})
              <input value={search} onChange={(e) => setSearch(e.target.value)} />
            </label>
            <textarea rows={10} value={edited}
              onChange={(e) => editText(e.target.value)} />
            <div className="controls">
              <button onClick={() => navigator.clipboard.writeText(edited)}>
                {t.copyText}</button>
              <button disabled={!history.length} onClick={() => {
                setEdited(history[history.length - 1]);
                setHistory(history.slice(0, -1));
              }}>{t.undoText}</button>
              <button onClick={() => editText(result.raw_text)}>
                {t.resetText}</button>
              <button className="primary inline" onClick={async () => {
                await api(`/api/v1/ocr/results/${result.id}/transcription`,
                  { method: "PUT", body: JSON.stringify({ text: edited }) });
                setStatus(t.saved);
              }}>{t.saveTranscription}</button>
              <a className="button-link"
                href={`/api/v1/ocr/results/${result.id}/export.txt`}>
                {t.exportTxt}</a>
            </div>
          </div>
        </div>)}
      {result && <ExtractionPanel t={t} ocrResultId={result.id} />}
      {result && <IdentityPanel t={t} ocrResultId={result.id} />}
    </section>
  );
}
