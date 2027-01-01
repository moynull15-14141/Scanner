import { useState } from "react";
import { api } from "./api";
import type { Strings } from "./i18n";

interface Candidate { field_id: string; label_en: string; label_bn: string;
  raw_value: string; normalized_value: string | null; confidence: number;
  validation_status: string; alternatives: string[] }
interface Extraction { id: string; document_type: string;
  classification_confidence: number; candidates: Candidate[];
  missing_required: string[]; layout_warnings: string[];
  manual_override: boolean }

export default function ExtractionPanel({ t, ocrResultId, onLocate }:
  { t: Strings; ocrResultId: string;
    /** Ask the evidence pane to show where a value sits on the page. */
    onLocate?: (value: string) => void }) {
  const [docType, setDocType] = useState("");
  const [extraction, setExtraction] = useState<Extraction | null>(null);
  const [decisions, setDecisions] = useState<Record<string,
    { action: string; value: string }>>({});
  const [schemaName, setSchemaName] = useState("");
  const [schemaFields, setSchemaFields] = useState(
    "applicant|Applicant|আবেদনকারী|name|text");
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");

  async function run() {
    setError("");
    try {
      const r = await api<{ id: string }>("/api/v1/extraction/jobs",
        { method: "POST", body: JSON.stringify(
          { ocr_result_id: ocrResultId, document_type: docType }) });
      for (let i = 0; i < 60; i++) {
        const job = await api<{ status: string }>(`/api/v1/jobs/${r.id}`);
        if (job.status === "succeeded") break;
        if (job.status === "failed") throw new Error(t.extractionFailed);
        await new Promise((resolve) => setTimeout(resolve, 500));
      }
      const list = await api<{ results: { id: string; job_id: string }[] }>(
        "/api/v1/extraction/results");
      const found = list.results.find((x) => x.job_id === r.id);
      if (found) {
        setExtraction(await api<Extraction>(
          `/api/v1/extraction/results/${found.id}`));
        setDecisions({});
      }
    } catch (err) {
      setError(String((err as Error).message));
    }
  }

  async function createSchema() {
    const fields = schemaFields.split("\n").filter(Boolean).map((line) => {
      const [id, label_en, label_bn, aliases, type] = line.split("|");
      return { id: id?.trim(), label_en: label_en?.trim(),
        label_bn: label_bn?.trim(),
        aliases: (aliases || "").split(",").map((a) => a.trim()).filter(Boolean),
        type: type?.trim() || "text" };
    });
    await api("/api/v1/extraction/schemas", { method: "POST",
      body: JSON.stringify({ name: schemaName || t.customSchemaName,
                             fields }) });
    setStatus(t.saved);
  }

  return (
    <div>
      <h3>{t.extraction}</h3>
      {error && <p className="error">{error}</p>}
      {status && <p className="ok">{status}</p>}
      <label>{t.documentType}
        <select value={docType} onChange={(e) => setDocType(e.target.value)}>
          <option value="">{t.autoClassify}</option>
          <option value="passport_like">{t.passportLike}</option>
          <option value="nid_like">{t.nidLike}</option>
          <option value="generic">{t.genericDoc}</option>
          <option value="unknown">{t.unknownDoc}</option>
        </select></label>
      <button className="primary inline" onClick={run}>{t.runExtraction}</button>

      {extraction && <>
        <p>{t.documentType}: <strong>{extraction.document_type}</strong>
          {" "}({t.confidence}: {Math.round(
            extraction.classification_confidence * 100)}%
          {extraction.manual_override ? " · manual override" : ""})</p>
        <p><small>{t.candidateNote} {t.locateNote}</small></p>
        {extraction.layout_warnings.length > 0 &&
          <p className="warning">{t.layoutWarnings}: {
            extraction.layout_warnings.join(", ")}</p>}
        {extraction.missing_required.length > 0 &&
          <p className="warning">{t.missingRequired}: {
            extraction.missing_required.join(", ")}</p>}
        <h4>{t.candidates} ({extraction.candidates.length})</h4>
        <div className="candidate-list">
          {extraction.candidates.map((c, i) => (
            <div key={i} className="candidate">
              <div className="field-head">
                <strong>{c.label_en} / {c.label_bn}</strong>
                <span className="badges">
                  {/* An extraction is a candidate and says so. §10: a
                      successful extraction is never a verification, so
                      nothing in this panel is labelled verified. */}
                  <span className="badge badge-info">{t.ocrCandidate}</span>
                  <span className={"badge " + (c.validation_status === "valid"
                    ? "badge-ok" : "badge-warn")}>
                    {t.validation}: {c.validation_status}</span>
                  <span className="badge">{t.confidence}: {c.confidence}%</span>
                </span>
              </div>
              {onLocate && <button className="link-button"
                onClick={() => onLocate(c.raw_value)}>
                {t.showOnDocument}</button>}
              <span>{t.rawValue}: {c.raw_value}</span>
              <span>{t.normalized}: {c.normalized_value ?? "—"}</span>
              {c.alternatives.length > 0 &&
                <span>Alternatives: {c.alternatives.join(" | ")}</span>}
              <input value={decisions[c.field_id]?.value ??
                  c.normalized_value ?? c.raw_value}
                onChange={(e) => setDecisions({ ...decisions,
                  [c.field_id]: { action: "edited", value: e.target.value } })} />
              <div className="controls">
                <button onClick={() => setDecisions({ ...decisions,
                  [c.field_id]: { action: "accepted",
                    value: c.normalized_value ?? c.raw_value } })}>
                  {t.accept}</button>
                <button onClick={() => setDecisions({ ...decisions,
                  [c.field_id]: { action: "rejected", value: "" } })}>
                  {t.reject}</button>
                {decisions[c.field_id] &&
                  <span>{decisions[c.field_id].action} ✓</span>}
              </div>
            </div>))}
        </div>
        <button onClick={async () => {
          await api(`/api/v1/extraction/results/${extraction.id}/decisions`,
            { method: "PUT", body: JSON.stringify({ decisions:
              Object.entries(decisions).map(([field_id, d]) =>
                ({ field_id, ...d })) }) });
          setStatus(t.saved);
        }}>{t.saveDecisions}</button>
      </>}

      <h4>{t.customSchema}</h4>
      <label>{t.schemaName}<input value={schemaName}
        onChange={(e) => setSchemaName(e.target.value)} /></label>
      <label>{t.schemaFields}
        <textarea rows={3} value={schemaFields}
          onChange={(e) => setSchemaFields(e.target.value)} /></label>
      <button onClick={createSchema}>{t.createSchema}</button>
    </div>
  );
}
