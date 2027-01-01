import { useEffect, useState } from "react";
import { api } from "./api";
import type { Strings } from "./i18n";

interface FieldState { field_id: string; resolved_value: string | null;
  status: string; reasons: string[]; alternatives: string[];
  mrz_value: string | null;
  candidates: { raw_value: string; normalized_value: string | null;
    confidence: number; side?: string }[] }
interface Identity { id: string; document_type: string;
  checksum_valid: boolean | null; fields: Record<string, FieldState>;
  verifications: { field_id: string; action: string; value: string }[] }

export default function IdentityPanel({ t, ocrResultId, onLocate }:
  { t: Strings; ocrResultId: string;
    onLocate?: (value: string) => void }) {
  const [docType, setDocType] = useState("passport_like");
  const [backOcrId, setBackOcrId] = useState("");
  const [ocrResults, setOcrResults] = useState<{ id: string;
    document_id: string }[]>([]);
  useEffect(() => {
    api<{ results: { id: string; document_id: string }[] }>(
      "/api/v1/ocr/results").then((r) => setOcrResults(r.results))
      .catch(() => undefined);
  }, [ocrResultId]);
  const [identity, setIdentity] = useState<Identity | null>(null);
  const [choices, setChoices] = useState<Record<string, string>>({});
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");

  async function run() {
    setError("");
    try {
      const r = await api<{ id: string }>("/api/v1/identity/jobs",
        { method: "POST", body: JSON.stringify(
          { ocr_result_id: ocrResultId, back_ocr_result_id: backOcrId,
            document_type: docType }) });
      for (let i = 0; i < 60; i++) {
        const job = await api<{ status: string }>(`/api/v1/jobs/${r.id}`);
        if (job.status === "succeeded") break;
        if (job.status === "failed") throw new Error(t.identityExtractionFailed);
        await new Promise((resolve) => setTimeout(resolve, 500));
      }
      const list = await api<{ results: { id: string; job_id: string }[] }>(
        "/api/v1/identity/results");
      const found = list.results.find((x) => x.job_id === r.id);
      if (found) setIdentity(await api<Identity>(
        `/api/v1/identity/results/${found.id}`));
    } catch (err) {
      setError(String((err as Error).message));
    }
  }

  const verifiedFields = new Set((identity?.verifications || [])
    .filter((v) => v.action === "verified").map((v) => v.field_id));

  return (
    <div>
      <h3>{t.identityReview}</h3>
      {error && <p className="error">{error}</p>}
      {status && <p className="ok">{status}</p>}
      <label>{t.documentType}
        <select value={docType} onChange={(e) => setDocType(e.target.value)}>
          <option value="passport_like">{t.passportLike}</option>
          <option value="nid_like">{t.nidLike}</option>
        </select></label>
      <label>{t.backSideOcr}
        <select value={backOcrId} onChange={(e) => setBackOcrId(e.target.value)}>
          <option value="">{t.noBackSide}</option>
          {ocrResults.filter((r) => r.id !== ocrResultId).map((r) => (
            <option key={r.id} value={r.id}>
              {r.id.slice(0, 8)} · {r.document_id.slice(0, 8)}</option>))}
        </select></label>
      <button className="primary inline" onClick={run}>{t.runIdentity}</button>

      {identity && <>
        <p>{t.mrzChecksum}: <strong>{
          identity.checksum_valid === null ? "—"
          : identity.checksum_valid ? t.checksumValid : t.checksumInvalid}
        </strong></p>
        <p className="warning">{t.authenticityNote}</p>
        <p><small>{t.confidenceVsVerified}</small></p>
        <div className="candidate-list">
          {Object.values(identity.fields).map((f) => (
            <div key={f.field_id} className="candidate">
              <div className="field-head">
                <strong>{f.field_id}</strong>
                <span className="badges">
                  {/* Three states, kept apart on purpose: the reader's
                      confidence, a resolved value, and a value a person
                      checked. Only the last one is a verification, and only
                      a verification is reusable downstream. */}
                  {verifiedFields.has(f.field_id)
                    ? <span className="badge badge-ok">{t.verifiedByYou}</span>
                    : f.status === "resolved"
                      ? <span className="badge badge-info">
                          {t.resolvedNotVerified}</span>
                      : <span className="badge badge-warn">
                          {t.fieldNeedsReview}</span>}
                  {f.candidates[0] && <span className="badge">
                    {t.confidence}: {f.candidates[0].confidence}%</span>}
                </span>
              </div>
              {onLocate && <button className="link-button"
                onClick={() => onLocate(f.resolved_value
                  || f.candidates[0]?.raw_value || "")}>
                {t.showOnDocument}</button>}
              <span>{f.status === "resolved"
                ? `${t.resolved}: ${f.resolved_value}`
                : `${t.reviewRequired} (${f.reasons.join(", ")})`}</span>
              {f.alternatives.length > 0 &&
                <span>{t.alternatives}: {f.alternatives.join(" | ")}</span>}
              {f.candidates.map((c, i) => (
                <small key={i}>{c.side || "front"} · {t.rawValue}: {c.raw_value}
                  {" "}· {t.normalized}: {c.normalized_value ?? "—"}
                  {" "}· {c.confidence}%</small>))}
              <input value={choices[f.field_id] ??
                  f.resolved_value ?? f.alternatives[0] ?? ""}
                onChange={(e) => setChoices(
                  { ...choices, [f.field_id]: e.target.value })} />
              <div className="controls">
                <button onClick={async () => {
                  const value = choices[f.field_id] ?? f.resolved_value
                    ?? f.alternatives[0] ?? "";
                  await api(`/api/v1/identity/results/${identity.id}/verify`,
                    { method: "PUT", body: JSON.stringify({ verifications: [
                      ...(identity.verifications || []),
                      { field_id: f.field_id, action: "verified", value }] }) });
                  setIdentity({ ...identity, verifications: [
                    ...(identity.verifications || []),
                    { field_id: f.field_id, action: "verified", value }] });
                  setStatus(t.saved);
                }}>{t.verify}</button>
                <button onClick={async () => {
                  await api(`/api/v1/identity/results/${identity.id}/verify`,
                    { method: "PUT", body: JSON.stringify({ verifications: [
                      ...(identity.verifications || []),
                      { field_id: f.field_id, action: "rejected", value: "" }] }) });
                  setStatus(t.saved);
                }}>{t.reject}</button>
                {verifiedFields.has(f.field_id) && <span>{t.verified} ✓</span>}
              </div>
            </div>))}
        </div>
        <button className="primary inline" onClick={async () => {
          try {
            const justifications: Record<string, string> = {};
            for (const f of Object.values(identity.fields)) {
              if (f.status !== "resolved") {
                justifications[f.field_id] =
                  t.reviewerSelected;
              }
            }
            await api("/api/v1/profiles/from-identity", { method: "POST",
              body: JSON.stringify({ identity_result_id: identity.id,
                justifications }) });
            setStatus(t.saved);
          } catch (err) { setError(String((err as Error).message)); }
        }}>{t.createProfileFromIdentity}</button>
      </>}
    </div>
  );
}
