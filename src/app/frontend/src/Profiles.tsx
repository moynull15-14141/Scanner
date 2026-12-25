import { useEffect, useState } from "react";
import { api } from "./api";
import type { Strings } from "./i18n";

interface Field { id: string; field_key: string; scope: string;
  link_id: string | null; value: string; status: string;
  human_verified: boolean; autofill_eligible: boolean }
interface ProfileDetail { id: string; display_name: string; fields: Field[];
  documents: { id: string; document_id: string; version_id: string;
    document_type: string; role: string; status: string;
    is_current: boolean }[];
  history: { field_key: string; action: string }[] }

const LABELS: Record<string, [string, string]> = {
  surname: ["Surname", "পদবি"], given_names: ["Given names", "নামের প্রথম অংশ"],
  full_name: ["Full name", "পূর্ণ নাম"], date_of_birth: ["Date of birth", "জন্ম তারিখ"],
  document_number: ["Document number", "নথি নম্বর"],
  expiry_date: ["Expiry date", "মেয়াদ শেষের তারিখ"],
  father_name: ["Father", "পিতা"], mother_name: ["Mother", "মাতা"],
  address: ["Address", "ঠিকানা"], nationality: ["Nationality", "জাতীয়তা"],
  sex: ["Sex", "লিঙ্গ"], phone: ["Phone", "ফোন"], email: ["Email", "ইমেইল"],
};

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
              <strong>{LABELS[f.field_key]?.[0] || f.field_key} / {LABELS[f.field_key]?.[1] || f.field_key}</strong>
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
        <ul>{detail.documents.map((d) => (
          <li key={d.id}>{d.document_type} {d.role} · {d.status}
            {d.is_current ? ` · ${t.current} ✓` : ""}
            {" "}· {d.document_id.slice(0, 8)} · v:{d.version_id.slice(0, 8)}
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
