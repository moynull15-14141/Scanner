import { useEffect, useState } from "react";
import { api } from "./api";
import type { Strings } from "./i18n";

interface Field { id: string; field_key: string; scope: string;
  link_id: string | null; value: string; status: string;
  human_verified: boolean; autofill_eligible: boolean }
interface ProfileDetail { id: string; display_name: string; fields: Field[];
  documents: { id: string; document_id: string; version_id: string;
    document_type: string; role: string }[];
  history: { field_key: string; action: string }[] }

export default function Profiles({ t }: { t: Strings }) {
  const [profiles, setProfiles] = useState<{ id: string;
    display_name: string }[]>([]);
  const [detail, setDetail] = useState<ProfileDetail | null>(null);
  const [name, setName] = useState("");
  const [fieldKey, setFieldKey] = useState("");
  const [fieldValue, setFieldValue] = useState("");
  const [error, setError] = useState("");

  async function refresh() {
    const r = await api<{ profiles: typeof profiles }>("/api/v1/profiles");
    setProfiles(r.profiles);
  }
  useEffect(() => { refresh().catch(() => undefined); }, []);

  return (
    <section className="card">
      <h2>{t.profiles}</h2>
      {error && <p className="error">{error}</p>}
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
          <button key={p.id} onClick={async () =>
            setDetail(await api<ProfileDetail>(`/api/v1/profiles/${p.id}`))}>
            {p.display_name}</button>))}
      </div>

      {detail && <>
        <h3>{detail.display_name}</h3>
        <h4>{t.personalInfo} · {t.fieldStatus}</h4>
        <div className="candidate-list">
          {detail.fields.map((f) => (
            <div key={f.id} className="candidate">
              <strong>{f.field_key}</strong>
              <span>{f.value}</span>
              <small>{f.scope === "person" ? t.personField : t.documentField}
                {" "}· {f.status}
                {f.human_verified ? ` · ${t.verified} ✓` : ""}
                {" "}· autofill: {f.autofill_eligible ? "eligible" : "no"}</small>
            </div>))}
        </div>
        <h4>{t.linkedDocuments} ({detail.documents.length})</h4>
        <ul>{detail.documents.map((d) => (
          <li key={d.id}>{d.document_type} {d.role} · {d.document_id.slice(0, 8)}
            {" "}· v:{d.version_id.slice(0, 8)}</li>))}</ul>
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
