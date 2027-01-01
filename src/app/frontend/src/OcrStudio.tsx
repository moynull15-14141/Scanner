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
interface Box { x: number; y: number; width: number; height: number }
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
  const [highlight, setHighlight] = useState<Box | null>(null);
  const [tab, setTab] = useState<"text" | "extraction" | "identity">("text");
  const [located, setLocated] = useState("");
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
    if (!res.ok) { setError(doc.title || t.uploadFailed); return; }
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


  /** Find a value in the page image, by the words OCR actually recognised.
   *
   * §10 asks for evidence beside the review, which means a reviewer must be
   * able to see where a proposed value came from. The extraction and identity
   * results do not carry pixel boxes, so the value is matched against the OCR
   * word list and the union of the matching run is highlighted.
   *
   * It returns false rather than a nearest guess. A value the reviewer typed
   * themselves is not on the document, and saying "not found in the
   * recognised words" is the honest answer; drawing a box around the closest
   * word would be an invented provenance.
   */
  const locate = useCallback((value: string): boolean => {
    const clean = (text: string) =>
      text.toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
    const tokens = (value || "").split(/\s+/).map(clean).filter(Boolean);
    const words = result?.words || [];
    if (!tokens.length || !words.length) { setHighlight(null); return false; }
    for (let i = 0; i + tokens.length <= words.length; i++) {
      const run = words.slice(i, i + tokens.length);
      const ok = run.every((w, j) => {
        const a = clean(w.text);
        return a === tokens[j] || (a.length > 2 && a.includes(tokens[j]))
          || (tokens[j].length > 2 && tokens[j].includes(a));
      });
      if (!ok) continue;
      const x = Math.min(...run.map((w) => w.x));
      const y = Math.min(...run.map((w) => w.y));
      setHighlight({
        x, y,
        width: Math.max(...run.map((w) => w.x + w.width)) - x,
        height: Math.max(...run.map((w) => w.y + w.height)) - y });
      return true;
    }
    setHighlight(null);
    return false;
  }, [result]);

  function onLocate(value: string) {
    setLocated(locate(value) ? t.onDocument : t.notOnDocument);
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
          {/* Evidence on the left, review on the right, and the evidence
              stays put while the reviewer scrolls the review -- which is
              what §10's split screen is for: correcting a value without
              losing sight of the page it came from. */}
          <div className="evidence-pane">
            <h3>{t.evidencePane}</h3>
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
            {/* A reader that returns rubbish at 37% confidence is behaving
                correctly -- it is reporting what it saw rather than inventing
                a document. What it was not doing is telling the operator what
                to do about it, which is the difference between an honest
                result and a useful one. */}
            {result.mean_confidence < 60 && (
              <div className="warning" role="status">
                <p>{t.lowConfidenceResult}</p>
                <p>{t.lowConfidenceFix}</p>
              </div>)}
            {located && <p className="status">{located}</p>}
            <p><small>{t.lowConfidence}</small></p>
            <div className="word-list">
              {result.words.map((w, i) => (
                <button key={i} className={w.confidence < 60 ? "low-conf" : ""}
                  title={`${t.confidence}: ${w.confidence}%`}
                  onClick={() => { setHighlight(w); setLocated(""); }}>
                  {w.text}</button>))}
            </div>
            <p><small>{t.confidenceVsVerified}</small></p>
          </div>

          <div>
            <div className="review-tabs" role="tablist"
                 aria-label={t.reviewPane}>
              {([["text", t.tabText], ["extraction", t.tabExtraction],
                 ["identity", t.tabIdentity]] as const).map(([key, label]) => (
                <button key={key} role="tab" aria-selected={tab === key}
                  onClick={() => setTab(key as typeof tab)}>{label}</button>))}
            </div>

            {tab === "text" && <>
              <h3>{t.rawText}</h3>
              <textarea readOnly rows={8} value={result.raw_text} />
              <h3>{t.correctedText}</h3>
              <label>{t.searchText} ({matches})
                <input value={search}
                  onChange={(e) => setSearch(e.target.value)} />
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
            </>}

            {tab === "extraction" && <ExtractionPanel t={t}
              ocrResultId={result.id} onLocate={onLocate} />}
            {tab === "identity" && <IdentityPanel t={t}
              ocrResultId={result.id} onLocate={onLocate} />}
          </div>
        </div>)}
    </section>
  );
}
