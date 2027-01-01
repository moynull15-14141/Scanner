import { useEffect, useState } from "react";
import { api } from "./api";
import type { Strings } from "./i18n";

interface Field { id: string; field_key: string; scope: string;
  link_id: string | null; value: string; status: string;
  human_verified: boolean; autofill_eligible: boolean;
  document_title?: string; document_state?: string }
interface ProfileDetail { id: string; display_name: string; fields: Field[];
  documents: { id: string; document_id: string; version_id: string;
    document_type: string; role: string; status: string;
    is_current: boolean; document_title?: string; state?: string;
    expires_at?: string | null }[];
  history: { field_key: string; action: string }[] }

/** The label for a field key, or the key itself when this build has no
 *  word for it. Showing the raw key is better than showing nothing: it is
 *  what the server called the field, and an operator can report it. */
function fieldLabel(t: Strings, key: string): string {
  const label = t[`field_${key}` as keyof Strings];
  return label ?? key;
}

/** Which instance this is, in one word the operator can act on. §11 asks
 *  for current, expired and superseded to be distinguishable; the server
 *  works the state out once, in the shared descriptor, and this only
 *  colours it. */
function stateBadge(t: Strings, state: string | undefined) {
  const word = { current: t.currentDoc, expired: t.expiredDoc,
    superseded: t.supersededDoc, not_current: t.notCurrentDoc
  }[state || ""] || state || "";
  const tone = { current: "badge-ok", expired: "badge-danger",
    superseded: "badge-warn" }[state || ""] || "";
  return word ? <span className={"badge " + tone}>{word}</span> : null;
}

export default function Profiles({ t }: { t: Strings }) {
  const [profiles, setProfiles] = useState<{ id: string;
    display_name: string }[]>([]);
  const [detail, setDetail] = useState<ProfileDetail | null>(null);
  const [name, setName] = useState("");
  const [fieldKey, setFieldKey] = useState("");
  const [fieldValue, setFieldValue] = useState("");
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [readiness, setReadiness] = useState<{ reusable_count: number;
    total_fields: number } | null>(null);
  const [attachDocs, setAttachDocs] = useState<{ id: string;
    title: string }[]>([]);
  const [attachId, setAttachId] = useState("");
  useEffect(() => {
    api<{ documents: { id: string; title: string }[] }>("/api/v1/documents")
      .then((r) => setAttachDocs(r.documents)).catch(() => undefined);
  }, []);

  async function refresh() {
    const r = await api<{ profiles: typeof profiles }>("/api/v1/profiles");
    setProfiles(r.profiles);
  }
  useEffect(() => { refresh().catch(() => undefined); }, []);

  return (
    <section className="card">
      <h2>{t.profiles}</h2>
      {error && <p className="error">{error}</p>}
      <label>{t.searchProfiles}<input value={query}
        onChange={async (e) => {
          setQuery(e.target.value);
          const r = await api<{ profiles: typeof profiles }>(
            `/api/v1/profiles/search?q=${encodeURIComponent(e.target.value)}`);
          setProfiles(r.profiles);
        }} /></label>
      <label>{t.profileName}<input value={name}
        onChange={(e) => setName(e.target.value)} /></label>
      <button className="primary inline" onClick={async () => {
        try {
          const created = await api<ProfileDetail>("/api/v1/profiles",
            { method: "POST", body: JSON.stringify({ display_name: name }) });
          setDetail(created); await refresh();
        } catch (err) { setError(String((err as Error).message)); }
      }}>{t.createProfile}</button>
      <div className="controls">
        {profiles.map((p) => (
          <button key={p.id} onClick={async () => {
            const d = await api<ProfileDetail>(`/api/v1/profiles/${p.id}`);
            setDetail(d);
            setReadiness(await api(`/api/v1/profiles/${p.id}/readiness`));
          }}>
            {p.display_name}</button>))}
      </div>

      {detail && <>
        <h3>{detail.display_name}</h3>
        <h4>{t.personalInfo} · {t.fieldStatus}</h4>
        <div className="candidate-list">
          {detail.fields.map((f) => (
            <div key={f.id} className="candidate">
              <div className="field-head">
                <strong>{fieldLabel(t, f.field_key)}</strong>
                <span className="badges">
                  {f.scope === "document"
                    ? <><span className="badge badge-info">
                        {t.fromDocument}: {f.document_title || "—"}</span>
                      {stateBadge(t, f.document_state)}</>
                    : <span className="badge">{t.personLevelValue}</span>}
                  {f.human_verified &&
                    <span className="badge badge-ok">{t.verified}</span>}
                </span>
              </div>
              <span>{f.value} <button onClick={() =>
                navigator.clipboard?.writeText(f.value)}>{t.copy}</button></span>
              <small>{f.scope === "person" ? t.personField : t.documentField}
                {" "}· {f.status}
                {f.human_verified ? ` · ${t.verified} ✓` : ""}
                {" "}· autofill: {f.autofill_eligible ? "eligible" : "no"}</small>
            </div>))}
        </div>
        <h4>{t.linkedDocuments} ({detail.documents.length})</h4>
        {readiness && <p>{t.readiness}: {readiness.reusable_count}/
          {readiness.total_fields} {t.reusable}</p>}
        <p><small>{t.instanceNote}</small></p>
        <ul className="instance-list">{detail.documents.map((d) => (
          <li key={d.id}>
            <strong>{d.document_title || d.document_id.slice(0, 8)}</strong>
            {" "}<span className="badge">{d.document_type}</span>
            {" "}{stateBadge(t, d.state)}
            {d.expires_at && <span className="badge badge-warn">
              {t.expiresOn} {String(d.expires_at).slice(0, 10)}</span>}
            <br /><small>{d.role} · {d.status} ·
              v:{d.version_id.slice(0, 8)}</small>
            <button disabled={d.status !== "active"} onClick={async () => setDetail(await api<ProfileDetail>(
              `/api/v1/profiles/${detail.id}/documents/${d.id}/select-current`,
              { method: "POST" }))}>{t.selectCurrent}</button>
            <select value={d.status} onChange={async (e) =>
              setDetail(await api<ProfileDetail>(
                `/api/v1/profiles/${detail.id}/documents/${d.id}/lifecycle`,
                { method: "POST", body: JSON.stringify(
                  { status: e.target.value }) }))}>
              <option value="active">active</option>
              <option value="expired">expired</option>
              <option value="superseded">superseded</option>
              <option value="archived">archived</option>
            </select></li>))}</ul>
        <h4>{t.attachDocument}</h4>
        <label>{t.selectDocument}
          <select value={attachId} onChange={(e) => setAttachId(e.target.value)}>
            <option value="">—</option>
            {attachDocs.map((d) => <option key={d.id} value={d.id}>
              {d.title}</option>)}
          </select></label>
        <button disabled={!attachId} onClick={async () => {
          try {
            setDetail(await api<ProfileDetail>(
              `/api/v1/profiles/${detail.id}/documents`,
              { method: "POST", body: JSON.stringify(
                { document_id: attachId }) }));
          } catch (err) { setError(String((err as Error).message)); }
        }}>{t.attachDocument}</button>
        <h4>{t.customField}</h4>
        <label>{t.fieldKey}<input value={fieldKey}
          onChange={(e) => setFieldKey(e.target.value)} /></label>
        <label>{t.fieldValue}<input value={fieldValue}
          onChange={(e) => setFieldValue(e.target.value)} /></label>
        <button onClick={async () => {
          try {
            setDetail(await api<ProfileDetail>(
              `/api/v1/profiles/${detail.id}/fields`,
              { method: "POST", body: JSON.stringify(
                { field_key: fieldKey, value: fieldValue }) }));
          } catch (err) { setError(String((err as Error).message)); }
        }}>{t.addField}</button>
        <h4>{t.history}</h4>
        <ul>{detail.history.slice(0, 20).map((h, i) => (
          <li key={i}>{h.field_key}: {h.action}</li>))}</ul>
      </>}
    </section>
  );
}
