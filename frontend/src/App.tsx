import { useEffect, useState } from "react";
import { api, setCsrf } from "./api";
import Documents from "./Documents";
import ScanStudio from "./ScanStudio";
import OcrStudio from "./OcrStudio";
import Profiles from "./Profiles";
import Cases from "./Cases";
import MobileCapture from "./MobileCapture";
import { TemplatesWorkspace, BatchWorkspace, SharingWorkspace, DevicesWorkspace } from "./Workspaces";
import PdfTools from "./PdfTools";
import FillForm from "./FillForm";
import { STRINGS, type Lang } from "./i18n";

interface Me { user: { username: string; display_name: string };
  workspace: { name: string }; role: string; locked: boolean; csrf_token: string }
interface Job { id: string; status: string; progress: number }
interface SystemInfo { version: string; encryption: { database_mode: string;
  plaintext_synthetic_only: boolean } }

export default function App() {
  const [lang, setLang] = useState<Lang>("en");
  const [theme, setTheme] = useState("dark");
  const [collapsed, setCollapsed] = useState(false);
  const t = STRINGS[lang];
  const [needsSetup, setNeedsSetup] = useState<boolean | null>(null);
  const [me, setMe] = useState<Me | null>(null);
  const [error, setError] = useState("");
  const [form, setForm] = useState({ username: "", display_name: "",
    password: "", workspace_name: "Professional Workspace" });
  const [job, setJob] = useState<Job | null>(null);
  const [info, setInfo] = useState<SystemInfo | null>(null);
  const [view, setView] = useState<"dashboard" | "documents" | "scan" | "ocr" | "profiles" | "pdf" | "forms" | "cases" | "mobile" | "jobs" | "audit" | "settings" | "templates" | "batch" | "sharing" | "devices">("dashboard");

  async function refresh() {
    const s = await api<{ needs_setup: boolean }>("/api/v1/auth/setup-status");
    setNeedsSetup(s.needs_setup);
    if (!s.needs_setup) {
      try {
        const m = await api<Me>("/api/v1/auth/me");
        setCsrf(m.csrf_token); setMe(m);
        if (!m.locked) setInfo(await api<SystemInfo>("/api/v1/system/info"));
      } catch { setMe(null); }
    }
  }
  useEffect(() => { refresh().catch((e) => setError(String(e.message || e))); }, []);

  async function submitAuth(e: React.FormEvent) {
    e.preventDefault(); setError("");
    try {
      if (needsSetup) {
        await api("/api/v1/auth/setup", { method: "POST", body: JSON.stringify(form) });
      }
      const r = await api<{ csrf_token: string }>("/api/v1/auth/login", {
        method: "POST",
        body: JSON.stringify({ username: form.username, password: form.password }) });
      setCsrf(r.csrf_token);
      await refresh();
    } catch (err) { setError(String((err as Error).message)); }
  }

  async function runDemoJob() {
    const j = await api<Job>("/api/v1/jobs", { method: "POST",
      body: JSON.stringify({ type: "demo_progress" }) });
    setJob(j);
    const source = new EventSource(`/api/v1/jobs/${j.id}/events`);
    source.addEventListener("progress", (ev) => {
      const data = JSON.parse((ev as MessageEvent).data) as Job;
      setJob(data);
      if (["succeeded", "failed"].includes(data.status)) source.close();
    });
    source.onerror = () => source.close();
  }

  const navPlanned = [
    { label: t.scanAdd, phase: "PH-05" }, { label: t.extractCopy, phase: "PH-06" },
    { label: t.pdfTools, phase: "PH-08" }, { label: t.profilesCases, phase: "PH-07" },
    { label: t.fillForm, phase: "PH-09" },
  ];

  if (needsSetup === null) return <main className="center">…</main>;

  if (!me) {
    return (
      <main className="center">
        <div className="card">
          <button className="lang" onClick={() => setLang(lang === "en" ? "bn" : "en")}>
            {t.language}</button>
          <h1>{t.appName}</h1><p>{t.tagline}</p>
          <h2>{needsSetup ? t.setupTitle : t.loginTitle}</h2>
          {error && <p className="error">{error}</p>}
          <form onSubmit={submitAuth}>
            <label>{t.username}<input required value={form.username}
              onChange={(e) => setForm({ ...form, username: e.target.value })} /></label>
            {needsSetup && <>
              <label>{t.displayName}<input required value={form.display_name}
                onChange={(e) => setForm({ ...form, display_name: e.target.value })} /></label>
              <label>{t.workspaceName}<input required value={form.workspace_name}
                onChange={(e) => setForm({ ...form, workspace_name: e.target.value })} /></label>
            </>}
            <label>{t.password}<input required type="password" value={form.password}
              onChange={(e) => setForm({ ...form, password: e.target.value })} /></label>
            <button className="primary" type="submit">
              {needsSetup ? t.setupButton : t.login}</button>
          </form>
        </div>
      </main>
    );
  }

  if (me.locked) {
    return (
      <main className="center"><div className="card">
        <h1>{t.appName}</h1><h2>{t.lock}</h2>
        {error && <p className="error">{error}</p>}
        <form onSubmit={async (e) => { e.preventDefault();
          try { await api("/api/v1/auth/unlock", { method: "POST",
            body: JSON.stringify({ password: form.password }) }); await refresh(); }
          catch (err) { setError(String((err as Error).message)); } }}>
          <label>{t.password}<input required type="password" value={form.password}
            onChange={(e) => setForm({ ...form, password: e.target.value })} /></label>
          <button className="primary" type="submit">{t.unlock}</button>
        </form>
      </div></main>
    );
  }

  return (
    <div className={`shell ${collapsed ? "collapsed" : ""}`} data-theme={theme === "system" ? (window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark") : theme}>
      <aside>
        <h1>{t.appName}</h1><p className="tagline">{t.tagline}</p>
        <h3>Workspace</h3>
        <button className={view === "dashboard" ? "active" : ""}
          onClick={() => setView("dashboard")}>◈ {t.dashboard}</button>
        <h3>Quick Tools</h3>
        <button className={view === "scan" ? "active" : ""}
          onClick={() => setView("scan")}>▣ {t.scanAdd}</button>
        <button className={view === "ocr" ? "active" : ""}
          onClick={() => setView("ocr")}>Aa {t.extractCopy}</button>
        <button className={view === "pdf" ? "active" : ""}
          onClick={() => setView("pdf")}>▤ {t.pdfTools}</button>
        <h3>Document Management</h3>
        <button className={view === "documents" ? "active" : ""}
          onClick={() => setView("documents")}>▦ {t.documents}</button>
        <button className={view === "profiles" ? "active" : ""}
          onClick={() => setView("profiles")}>◎ Profiles</button>
        <button className={view === "cases" ? "active" : ""}
          onClick={() => setView("cases")}>▧ Cases</button>
        <h3>Automation</h3>
        <button className={view === "forms" ? "active" : ""}
          onClick={() => setView("forms")}>✎ {t.fillForm}</button>
        <button className={view === "templates" ? "active" : ""}
          onClick={() => setView("templates")}>▩ Templates</button>
        <button className={view === "batch" ? "active" : ""}
          onClick={() => setView("batch")}>≡ Batch &amp; Workflows</button>
        <h3>Devices &amp; Integrations</h3>
        <button className={view === "devices" ? "active" : ""}
          onClick={() => setView("devices")}>⬡ Devices</button>
        <button className={view === "mobile" ? "active" : ""}
          onClick={() => setView("mobile")}>▯ Mobile Capture</button>
        <h3>Administration</h3>
        <button className={view === "sharing" ? "active" : ""}
          onClick={() => setView("sharing")}>⇪ Sharing &amp; Collection</button>
        <button className={view === "jobs" ? "active" : ""}
          onClick={() => setView("jobs")}>◔ {t.jobs}</button>
        {me.role === "admin" && <>
          <button className={view === "audit" ? "active" : ""}
            onClick={() => setView("audit")}>☰ {t.audit}</button>
          <button className={view === "settings" ? "active" : ""}
            onClick={() => setView("settings")}>⚙ {t.settings}</button>
        </>}
      </aside>
      <main>
        <header>
          <div>{t.welcome}, {me.user.display_name} · {me.workspace.name} ·
            {t.role}: {me.role}</div>
          <div>
            <button aria-label="Toggle sidebar" onClick={() => setCollapsed(!collapsed)}>☰</button>
            <button aria-label="Toggle theme" onClick={() => setTheme(theme === "dark" ? "light" : theme === "light" ? "system" : "dark")}>
              {theme === "dark" ? "Light" : theme === "light" ? "System" : "Dark"}</button>
            <button onClick={() => setLang(lang === "en" ? "bn" : "en")}>{t.language}</button>
            <button onClick={async () => {
              await api("/api/v1/auth/lock", { method: "POST" }); await refresh(); }}>
              {t.lock}</button>
            <button onClick={async () => {
              await api("/api/v1/auth/logout", { method: "POST" });
              setMe(null); setInfo(null); }}>{t.logout}</button>
          </div>
        </header>
        {info?.encryption.plaintext_synthetic_only
          ? <p className="warning">{t.syntheticWarning}</p>
          : <p className="ok">{t.encryptedMode}</p>}
        {view === "documents" && <Documents t={t} role={me.role} />}
        {view === "scan" && <ScanStudio t={t} />}
        {view === "ocr" && <OcrStudio t={t} />}
        {view === "profiles" && <Profiles t={t} />}
        {view === "pdf" && <PdfTools t={t} />}
        {view === "forms" && <FillForm t={t} />}
        {view === "cases" && <Cases />}
        {view === "mobile" && <MobileCapture />}
        {view === "jobs" && <SystemList kind="jobs" />}
        {view === "audit" && <SystemList kind="audit" />}
        {view === "settings" && <SettingsView />}
        {view === "templates" && <TemplatesWorkspace />}
        {view === "batch" && <BatchWorkspace />}
        {view === "sharing" && <SharingWorkspace />}
        {view === "devices" && <DevicesWorkspace />}
        {view === "dashboard" && <Dashboard info={info} setView={setView} />}
      </main>
    </div>
  );
}

function SystemList({ kind }: { kind: "jobs" | "audit" }) {
  const [rows, setRows] = useState<any[]>([]);
  useEffect(() => {
    api(`/api/v1/system/${kind}`).then((r: any) =>
      setRows(r.jobs || r.events || []));
  }, [kind]);
  return (<main className="card"><h2>{kind === "jobs" ? "Jobs / কাজ" : "Audit / অডিট"}</h2>
    {rows.map((r) => <p key={r.id}>{r.type || r.action} — {r.status || r.object_type}
      · {r.created_at}</p>)}
    {!rows.length && <p>No records yet.</p>}</main>);
}
function SettingsView() {
  const [settings, setSettings] = useState<any>(null);
  useEffect(() => { api("/api/v1/admin/settings").then(
    (r: any) => setSettings(r.settings)); }, []);
  if (!settings) return <main className="card">…</main>;
  return (<main className="card"><h2>Settings / সেটিংস</h2>
    <p>Language: {settings.language}</p>
    <p>Retention: {settings.retention_days} days</p>
    <p>OCR language: {settings.ocr_language}</p>
    <p>Session: {settings.session_minutes} minutes</p></main>);
}

function Dashboard({ info, setView }: { info: any; setView: (v: any) => void }) {
  const [stats, setStats] = useState<any>({});
  useEffect(() => {
    Promise.all([
      api("/api/v1/documents").catch(() => ({})),
      api("/api/v1/profiles").catch(() => ({})),
      api("/api/v1/cases").catch(() => ({})),
      api("/api/v1/system/jobs").catch(() => ({})),
    ]).then(([docs, profiles, cases, jobs]: any[]) => setStats({
      documents: docs.documents?.length ?? 0,
      profiles: profiles.profiles?.length ?? 0,
      cases: cases.cases?.length ?? 0,
      jobs: jobs.jobs?.length ?? 0,
    }));
  }, []);
  return (<>
    <section className="card"><h2>Dashboard</h2>
      <div className="stats">
        <div className="stat"><b>{stats.documents ?? "…"}</b>Documents</div>
        <div className="stat"><b>{stats.profiles ?? "…"}</b>Profiles</div>
        <div className="stat"><b>{stats.cases ?? "…"}</b>Cases</div>
        <div className="stat"><b>{stats.jobs ?? "…"}</b>Jobs</div>
      </div>
      <div className="controls">
        <button onClick={() => setView("scan")}>Smart Scan</button>
        <button onClick={() => setView("ocr")}>Extract &amp; Copy Text</button>
        <button onClick={() => setView("pdf")}>PDF &amp; Image Tools</button>
        <button onClick={() => setView("forms")}>Form Filling</button>
        <button onClick={() => setView("mobile")}>Mobile Capture</button>
      </div>
      <p>Integrations: Browser extension, Windows companion and scanner
        are environment-blocked until PH-12.05 device validation.</p>
    </section>
    <section className="card"><h2>System</h2>
      <p>Version: {info?.version} · Encryption: {info?.encryption.database_mode}</p>
    </section></>);
}
