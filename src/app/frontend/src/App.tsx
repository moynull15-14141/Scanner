import { lazy, Suspense, useCallback, useEffect, useMemo, useState } from "react";
import { api, setCsrf } from "./api";
import Documents from "./Documents";
import Profiles from "./Profiles";
import Cases from "./Cases";
import FillForm from "./FillForm";
import Dashboard from "./Dashboard";
import SettingsWorkspace from "./SettingsWorkspace";
import { JobsWorkspace, AuditWorkspace } from "./ActivityWorkspaces";
import { TemplatesWorkspace, BatchWorkspace, SharingWorkspace,
         DevicesWorkspace } from "./Workspaces";
import { STRINGS, type Lang, type Strings } from "./i18n";

/* The heavy workspaces load when they are opened, not when the application
   does. F-UX-005: the PDF worker was already split, but every workspace sat
   in one initial chunk whether or not anyone opened it. */
const ScanStudio = lazy(() => import("./ScanStudio"));
const OcrStudio = lazy(() => import("./OcrStudio"));
const PdfTools = lazy(() => import("./PdfTools"));
const SecurityWorkspace = lazy(() => import("./SecurityWorkspace"));

interface Me {
  user: { id: string; username: string; display_name: string };
  workspace: { name: string }; role: string; locked: boolean;
  /* REC-08 Phase M: the server gates every workspace call on the second
     factor; until this arrived the interface had no way to know, so it
     rendered a whole application whose every action failed (F-MFA-001). */
  mfa_required?: boolean;
  csrf_token: string;
}
interface SystemInfo {
  version: string;
  encryption: { database_mode: string; plaintext_synthetic_only: boolean };
}

export type View =
  | "dashboard" | "documents" | "scan" | "ocr" | "profiles" | "pdf"
  | "forms" | "cases" | "jobs" | "audit" | "settings" | "templates"
  | "batch" | "sharing" | "devices" | "security";

type Theme = "light" | "dark" | "system";

/** A preference that survives a reload, as section 7 requires. */
function useStored<T extends string | boolean>(key: string, fallback: T) {
  const [value, setValue] = useState<T>(() => {
    try {
      const raw = localStorage.getItem(`scaner.${key}`);
      if (raw === null) return fallback;
      return (raw === "true" ? true : raw === "false" ? false : raw) as T;
    } catch { return fallback; }
  });
  const set = useCallback((next: T) => {
    setValue(next);
    try { localStorage.setItem(`scaner.${key}`, String(next)); }
    catch { /* storage unavailable; the preference lasts this session */ }
  }, [key]);
  return [value, set] as const;
}

/**
 * Put the resolved theme on <html>.
 *
 * It used to go on a div inside the shell, which left the login and lock
 * screens -- rendered outside the shell -- on whatever the default was, and
 * it resolved "system" once at render, so a machine that switched to light
 * while SCANER was open stayed dark until a reload.
 */
function useTheme(preference: Theme) {
  useEffect(() => {
    const media = window.matchMedia("(prefers-color-scheme: light)");
    const apply = () => {
      const resolved = preference === "system"
        ? (media.matches ? "light" : "dark") : preference;
      document.documentElement.setAttribute("data-theme", resolved);
    };
    apply();
    if (preference !== "system") return;
    media.addEventListener("change", apply);
    return () => media.removeEventListener("change", apply);
  }, [preference]);
}

interface NavEntry { view: View; icon: string; label: keyof Strings;
                     adminOnly?: boolean }
interface NavGroup { heading: keyof Strings; items: NavEntry[] }

const NAV: NavGroup[] = [
  { heading: "navWorkspace", items: [
    { view: "dashboard", icon: "\u25C8", label: "dashboard" }] },
  { heading: "navQuickTools", items: [
    { view: "scan", icon: "\u25A3", label: "scanAdd" },
    { view: "ocr", icon: "Aa", label: "extractCopy" },
    { view: "pdf", icon: "\u25A4", label: "pdfTools" }] },
  { heading: "navDocuments", items: [
    { view: "documents", icon: "\u25A6", label: "documents" },
    { view: "profiles", icon: "\u25CE", label: "profiles" },
    { view: "cases", icon: "\u25A7", label: "cases" }] },
  { heading: "navAutomation", items: [
    { view: "forms", icon: "\u270E", label: "fillForm" },
    { view: "templates", icon: "\u25A9", label: "templates" },
    { view: "batch", icon: "\u2261", label: "batchWorkflows" }] },
  { heading: "navDevices", items: [
    { view: "devices", icon: "\u2B21", label: "devices" }] },
  { heading: "navAdmin", items: [
    { view: "sharing", icon: "\u21EA", label: "sharingCollection" },
    { view: "jobs", icon: "\u25D4", label: "jobs" },
    /* Not adminOnly: the second factor belongs to the person signed in,
       not to the workspace, so every role must be able to reach it. */
    { view: "security", icon: "\u26BF", label: "signInSecurity" },
    { view: "audit", icon: "\u2630", label: "audit", adminOnly: true },
    { view: "settings", icon: "\u2699", label: "settings", adminOnly: true }] },
];

export default function App() {
  const [lang, setLang] = useStored<Lang>("lang", "en");
  const [theme, setTheme] = useStored<Theme>("theme", "dark");
  const [collapsed, setCollapsed] = useStored<boolean>("collapsed", false);
  const [view, setView] = useState<View>("dashboard");
  const t = STRINGS[lang];
  useTheme(theme);

  const [needsSetup, setNeedsSetup] = useState<boolean | null>(null);
  const [me, setMe] = useState<Me | null>(null);
  const [error, setError] = useState("");
  const [form, setForm] = useState({ username: "", display_name: "",
    password: "", workspace_name: "Professional Workspace" });
  const [info, setInfo] = useState<SystemInfo | null>(null);
  /* Its own field, not the password box: a one-time code is not a password
     and must not share its state, its autofill name or its history. */
  const [mfaCode, setMfaCode] = useState("");

  const refresh = useCallback(async () => {
    const s = await api<{ needs_setup: boolean }>("/api/v1/auth/setup-status");
    setNeedsSetup(s.needs_setup);
    if (!s.needs_setup) {
      try {
        const m = await api<Me>("/api/v1/auth/me");
        setCsrf(m.csrf_token); setMe(m);
        /* A session that has not satisfied the second factor is authorised
           for nothing but completing it, so /system/info answers 401. Asking
           anyway threw into the catch below and signed the operator back out
           -- which is how F-MFA-001 presented: a correct password returned
           you to the login form for ever. */
        if (!m.locked && !m.mfa_required) {
          setInfo(await api<SystemInfo>("/api/v1/system/info"));
        }
      } catch { setMe(null); }
    }
  }, []);
  useEffect(() => {
    refresh().catch((e) => setError(String(e.message || e)));
  }, [refresh]);

  /* The stored workspace language is applied on load, because a preference
     the server keeps and the interface ignores is not a preference. An
     explicit choice made in this browser still wins over it. */
  useEffect(() => {
    if (!me || me.locked || me.mfa_required) return;
    let cancelled = false;
    api<{ settings: { language?: string } }>("/api/v1/admin/settings")
      .then((r) => {
        const stored = r.settings?.language;
        if (cancelled || !stored) return;
        if (localStorage.getItem("scaner.lang")) return;
        if (stored === "en" || stored === "bn") setLang(stored);
      })
      .catch(() => { /* a non-admin may not read settings; keep the default */ });
    return () => { cancelled = true; };
  }, [me, setLang]);

  async function submitAuth(e: React.FormEvent) {
    e.preventDefault(); setError("");
    try {
      if (needsSetup) {
        await api("/api/v1/auth/setup", { method: "POST",
          body: JSON.stringify(form) });
      }
      const r = await api<{ csrf_token: string }>("/api/v1/auth/login", {
        method: "POST",
        body: JSON.stringify({ username: form.username,
                               password: form.password }) });
      setCsrf(r.csrf_token);
      await refresh();
    } catch (err) { setError(String((err as Error).message)); }
  }

  const themeLabel = theme === "dark" ? t.themeDark
    : theme === "light" ? t.themeLight : t.themeSystem;

  const groups = useMemo(() => NAV.map((g) => ({
    ...g,
    items: g.items.filter((i) => !i.adminOnly || me?.role === "admin"),
  })).filter((g) => g.items.length), [me?.role]);

  if (needsSetup === null) {
    return <main className="center"><p className="muted">{t.loading}</p></main>;
  }

  if (!me) {
    return (
      <main className="center">
        <div className="card">
          <button className="lang btn-sm"
            onClick={() => setLang(lang === "en" ? "bn" : "en")}>
            {t.language}</button>
          <h1>{t.appName}</h1>
          <p className="tagline">{t.tagline}</p>
          <h2>{needsSetup ? t.setupTitle : t.loginTitle}</h2>
          {error && <p className="error" role="alert">{error}</p>}
          <form onSubmit={submitAuth}>
            <label>{t.username}
              <input required autoComplete="username" value={form.username}
                onChange={(e) => setForm({ ...form,
                  username: e.target.value })} /></label>
            {needsSetup && <>
              <label>{t.displayName}
                <input required value={form.display_name}
                  onChange={(e) => setForm({ ...form,
                    display_name: e.target.value })} /></label>
              <label>{t.workspaceName}
                <input required value={form.workspace_name}
                  onChange={(e) => setForm({ ...form,
                    workspace_name: e.target.value })} /></label>
            </>}
            <label>{t.password}
              <input required type="password" autoComplete="current-password"
                value={form.password}
                onChange={(e) => setForm({ ...form,
                  password: e.target.value })} /></label>
            <button className="primary" type="submit">
              {needsSetup ? t.setupButton : t.login}</button>
          </form>
        </div>
      </main>
    );
  }

  /* The second step. The password has been accepted; the session exists and
     is authorised for exactly this. Shown before the lock screen because a
     session that has not completed MFA has no workspace to lock. */
  if (me.mfa_required) {
    return (
      <main className="center"><div className="card">
        <h1>{t.appName}</h1><h2>{t.mfaChallengeTitle}</h2>
        <p className="tagline">{t.mfaChallengeNote}</p>
        {error && <p className="error" role="alert">{error}</p>}
        <form onSubmit={async (e) => {
          e.preventDefault(); setError("");
          try {
            await api("/api/v1/auth/mfa/verify", { method: "POST",
              body: JSON.stringify({ code: mfaCode.trim() }) });
            setMfaCode("");
            await refresh();
          } catch (err) { setError(String((err as Error).message)); }
        }}>
          <label>{t.authenticatorCode}
            <input required autoFocus inputMode="numeric" data-mfa="challenge"
              autoComplete="one-time-code" value={mfaCode}
              onChange={(e) => setMfaCode(e.target.value)} /></label>
          <button className="primary" type="submit">{t.confirmCode}</button>
        </form>
        <button className="btn-sm" onClick={async () => {
          await api("/api/v1/auth/logout", { method: "POST" });
          setMe(null); setInfo(null); }}>{t.logout}</button>
      </div></main>
    );
  }

  if (me.locked) {
    return (
      <main className="center"><div className="card">
        <h1>{t.appName}</h1><h2>{t.lock}</h2>
        {error && <p className="error" role="alert">{error}</p>}
        <form onSubmit={async (e) => {
          e.preventDefault();
          try {
            await api("/api/v1/auth/unlock", { method: "POST",
              body: JSON.stringify({ password: form.password }) });
            await refresh();
          } catch (err) { setError(String((err as Error).message)); }
        }}>
          <label>{t.password}
            <input required type="password" autoComplete="current-password"
              value={form.password}
              onChange={(e) => setForm({ ...form,
                password: e.target.value })} /></label>
          <button className="primary" type="submit">{t.unlock}</button>
        </form>
      </div></main>
    );
  }

  return (
    <div className={`shell ${collapsed ? "collapsed" : ""}`}>
      <a className="skip-link" href="#content">{t.skipToContent}</a>
      <aside aria-label={t.navWorkspace}>
        <h1>{t.appName}</h1>
        <p className="tagline">{t.tagline}</p>
        {groups.map((group) => (
          <div key={group.heading}>
            <h3>{t[group.heading]}</h3>
            {group.items.map((item) => (
              <button key={item.view} data-view={item.view}
                className={view === item.view ? "active" : ""}
                aria-current={view === item.view ? "page" : undefined}
                title={collapsed ? t[item.label] : undefined}
                onClick={() => setView(item.view)}>
                <span className="nav-icon" aria-hidden="true">{item.icon}</span>
                <span className="nav-label">{t[item.label]}</span>
              </button>
            ))}
          </div>
        ))}
      </aside>

      <main id="content">
        <header className="appbar">
          <div className="who">
            {t.welcome}, <strong>{me.user.display_name}</strong>{" · "}
            {me.workspace.name} · {t.role}: {me.role}
          </div>
          <div className="actions">
            <button className="icon-btn" data-act="collapse"
              aria-label={t.toggleSidebar}
              aria-pressed={collapsed}
              onClick={() => setCollapsed(!collapsed)}>&#9776;</button>
            <button className="btn-sm" data-act="theme"
              aria-label={`${t.toggleTheme}: ${themeLabel}`}
              onClick={() => setTheme(theme === "dark" ? "light"
                : theme === "light" ? "system" : "dark")}>
              {themeLabel}</button>
            <button className="btn-sm" data-act="lang"
              aria-label={t.language}
              onClick={() => setLang(lang === "en" ? "bn" : "en")}>
              {t.language}</button>
            <button className="btn-sm" onClick={async () => {
              await api("/api/v1/auth/lock", { method: "POST" });
              await refresh(); }}>{t.lock}</button>
            <button className="btn-sm" onClick={async () => {
              await api("/api/v1/auth/logout", { method: "POST" });
              setMe(null); setInfo(null); }}>{t.logout}</button>
          </div>
        </header>

        {info?.encryption.plaintext_synthetic_only
          ? <p className="warning" role="status">{t.syntheticWarning}</p>
          : <p className="ok" role="status">{t.encryptedMode}</p>}

        <Suspense fallback={<p className="muted">{t.loading}</p>}>
          {view === "dashboard" && <Dashboard t={t} setView={setView}
                                              info={info} />}
          {view === "documents" && <Documents t={t} role={me.role} />}
          {view === "scan" && <ScanStudio t={t} />}
          {view === "ocr" && <OcrStudio t={t} />}
          {view === "profiles" && <Profiles t={t} />}
          {view === "pdf" && <PdfTools t={t} />}
          {view === "forms" && <FillForm t={t} />}
          {view === "cases" && <Cases t={t} />}
          {view === "jobs" && <JobsWorkspace t={t} role={me.role} />}
          {view === "audit" && <AuditWorkspace t={t} />}
          {view === "settings" && <SettingsWorkspace t={t} lang={lang}
                                                     setLang={setLang} />}
          {view === "templates" && <TemplatesWorkspace t={t} />}
          {view === "batch" && <BatchWorkspace t={t} />}
          {view === "sharing" && <SharingWorkspace t={t} />}
          {view === "devices" && <DevicesWorkspace t={t} />}
          {view === "security" && <SecurityWorkspace t={t} role={me.role}
                                                     userId={me.user.id} />}
        </Suspense>
      </main>
    </div>
  );
}
