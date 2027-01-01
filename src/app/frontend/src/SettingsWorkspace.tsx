import { useEffect, useState } from "react";
import { api } from "./api";
import type { Lang, Strings } from "./i18n";

/**
 * Phase M -- settings that are settings (F-UX-001).
 *
 * What stood here was four lines of text: the four stored values printed,
 * with no control of any kind. The server accepted `body: dict` with no
 * schema, and two of the four settings were read by nothing at all.
 *
 * Each row below states where the server enforces that setting, read from
 * the endpoint rather than written here, so a control cannot keep claiming
 * to take effect after the enforcement site is removed. A non-admin sees
 * the same values and no controls, because the server refuses the write
 * and an interface that pretends otherwise is worse than a read-only one.
 */

interface Settings {
  language: string;
  retention_days: number;
  ocr_language: string;
  session_minutes: number;
}

interface Payload {
  settings: Settings;
  enforced_by?: Record<string, string>;
  can_edit?: boolean;
}

interface Props {
  t: Strings;
  lang: Lang;
  setLang: (l: Lang) => void;
}

const OCR_LANGUAGES = ["eng", "ben", "ben+eng"];

export default function SettingsWorkspace({ t, lang, setLang }: Props) {
  const [saved, setSaved] = useState<Settings | null>(null);
  const [draft, setDraft] = useState<Settings | null>(null);
  const [enforced, setEnforced] = useState<Record<string, string>>({});
  const [canEdit, setCanEdit] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  const load = async () => {
    try {
      const r = await api<Payload>("/api/v1/admin/settings");
      setSaved(r.settings); setDraft(r.settings);
      setEnforced(r.enforced_by || {});
      setCanEdit(Boolean(r.can_edit));
      setError("");
    } catch (e) { setError(String((e as Error).message)); }
  };
  useEffect(() => { void load(); }, []);

  if (error && !draft) return <p className="error" role="alert">{error}</p>;
  if (!draft || !saved) return <p className="muted">{t.loading}</p>;

  const dirty = JSON.stringify(draft) !== JSON.stringify(saved);

  /* Validated here as well as on the server, so the operator is told what
     is wrong before the round trip -- not instead of it. The server is the
     authority; this is only an earlier message. */
  const problems: string[] = [];
  if (!(draft.retention_days >= 1 && draft.retention_days <= 36500)) {
    problems.push(`${t.retentionDays}: 1\u201336500`);
  }
  if (!(draft.session_minutes >= 5 && draft.session_minutes <= 10080)) {
    problems.push(`${t.sessionMinutes}: 5\u201310080`);
  }

  const save = async () => {
    setBusy(true); setNotice(""); setError("");
    try {
      const r = await api<Payload>("/api/v1/admin/settings", {
        method: "PUT", body: JSON.stringify(draft) });
      setSaved(r.settings); setDraft(r.settings);
      setNotice(t.settingsSaved);
      /* The interface language setting is applied immediately, because a
         stored preference the application ignores is not a preference. */
      if (r.settings.language === "en" || r.settings.language === "bn") {
        if (r.settings.language !== lang) setLang(r.settings.language);
      }
    } catch (e) { setError(String((e as Error).message)); }
    finally { setBusy(false); }
  };

  const where = (key: keyof Settings) => (
    enforced[key]
      ? <span className="tagline">{t.enforcedServerSide}: {enforced[key]}</span>
      : <span className="tagline warning-text">{t.notEnforced}</span>
  );

  return (
    <div className="stack">
      <div className="page-head">
        <h2>{t.settings}</h2>
        <div className="controls">
          {dirty && <span className="badge warn">{t.unsavedChanges}</span>}
          <button className="btn-sm" onClick={() => setDraft(saved)}
            disabled={!dirty || busy}>{t.cancel}</button>
          <button className="primary btn-sm" onClick={() => void save()}
            disabled={!canEdit || !dirty || busy || problems.length > 0}>
            {t.save}</button>
        </div>
      </div>

      {!canEdit && <p className="warning" role="status">
        {t.settingsReadOnly}</p>}
      {error && <p className="error" role="alert">{error}</p>}
      {notice && <p className="ok" role="status">{notice}</p>}
      {problems.length > 0 && (
        <p className="error" role="alert">{problems.join(" \u00b7 ")}</p>)}

      <section className="panel">
        <h3>{t.settingsGeneral}</h3>
        <label>{t.interfaceLanguage}
          <select value={draft.language} disabled={!canEdit}
            onChange={(e) => setDraft({ ...draft,
              language: e.target.value })}>
            <option value="en">English</option>
            <option value="bn">বাংলা</option>
          </select></label>
        {where("language")}
      </section>

      <section className="panel">
        <h3>{t.settingsOcr}</h3>
        <label>{t.defaultOcrLanguage}
          <select value={draft.ocr_language} disabled={!canEdit}
            onChange={(e) => setDraft({ ...draft,
              ocr_language: e.target.value })}>
            {OCR_LANGUAGES.map((l) => (
              <option key={l} value={l}>{l}</option>))}
          </select></label>
        {where("ocr_language")}
      </section>

      <section className="panel">
        <h3>{t.settingsSecurity}</h3>
        <label>{t.sessionMinutes}
          <input type="number" min={5} max={10080} disabled={!canEdit}
            value={draft.session_minutes}
            onChange={(e) => setDraft({ ...draft,
              session_minutes: Number(e.target.value) })} /></label>
        {where("session_minutes")}
        <p className="tagline">{t.restartRequired}</p>
      </section>

      <section className="panel">
        <h3>{t.settingsRetention}</h3>
        <label>{t.retentionDays}
          <input type="number" min={1} max={36500} disabled={!canEdit}
            value={draft.retention_days}
            onChange={(e) => setDraft({ ...draft,
              retention_days: Number(e.target.value) })} /></label>
        {where("retention_days")}
        <p className="tagline">{t.retentionNote}</p>
      </section>
    </div>
  );
}
