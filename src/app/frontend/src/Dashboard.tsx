import { useEffect, useState } from "react";
import { api } from "./api";
import type { Strings } from "./i18n";
import type { View } from "./App";

/**
 * Phase D -- the operational dashboard.
 *
 * What stood here was four hardcoded sentences and a "Run demo job" button.
 * Everything below is read from an endpoint that measures it, and a count
 * that could not be read says so rather than showing a zero. A zero and an
 * unreadable number look the same on a card, which is how a dashboard
 * starts lying.
 */

interface SystemInfo {
  version: string;
  encryption: { database_mode: string; plaintext_synthetic_only: boolean };
}

interface Props {
  t: Strings;
  setView: (v: View) => void;
  info: SystemInfo | null;
}

interface JobRow {
  id: string; type: string; status: string;
  progress: number; created_at: string;
}
interface AuditRow {
  id: string; action: string; object_type: string;
  object_id: string; created_at: string;
}

/** null means "not read": distinct from 0, which means "read, and none". */
interface Counts {
  documents: number | null;
  profiles: number | null;
  cases: number | null;
  pendingVerification: number | null;
  expiring: number | null;
  captures: number | null;
}

const EMPTY: Counts = {
  documents: null, profiles: null, cases: null,
  pendingVerification: null, expiring: null, captures: null,
};

function days(iso: string | null | undefined): number | null {
  if (!iso) return null;
  const at = Date.parse(iso);
  if (Number.isNaN(at)) return null;
  return Math.floor((at - Date.now()) / 86_400_000);
}

export default function Dashboard({ t, setView, info }: Props) {
  const [counts, setCounts] = useState<Counts>(EMPTY);
  const [jobs, setJobs] = useState<JobRow[] | null>(null);
  const [activity, setActivity] = useState<AuditRow[] | null>(null);
  const [unreadable, setUnreadable] = useState<string[]>([]);
  const [busy, setBusy] = useState(true);

  const load = async () => {
    setBusy(true);
    const failed: string[] = [];
    const next: Counts = { ...EMPTY };

    /* The reason is kept, not just the fact: "could not be read" with no
       reason is the kind of honest-looking message that stops anyone
       finding out why. */
    const read = <T,>(label: string, path: string, pick: (r: T) => void) =>
      async () => {
        try { pick(await api<T>(path)); }
        catch (e) { failed.push(`${label} (${(e as Error).message})`); }
      };

    /* Six reads, in two groups of three.
     *
     * The first version fired all six at once and lost three of them on
     * most loads, with "Failed to fetch" -- a socket reset, not an HTTP
     * error, so the workspace could not even say what went wrong. That was
     * registered as F-PERF-001 and bounded here, because a dashboard is not
     * the place to diagnose a transport fault.
     *
     * The cause has since been found and fixed in the engine: the encrypted
     * workspace was using a five-connection thread pool, and past five the
     * server stopped accepting connections. Measured before and after on the
     * one changed line, sixteen concurrent requests went from 96 failures to
     * none (audit/SCANER-REC-08/scripts/measure_concurrency.py).
     *
     * The grouping stays anyway. It costs one round trip, it keeps a
     * workspace that loads on every visit away from the edge of whatever the
     * next limit turns out to be, and a dashboard has no reason to be the
     * heaviest burst the application makes.
     */
    const batches = [
      [read<{ documents: any[] }>(t.documents, "/api/v1/documents", (r) => {
        const rows = r.documents || [];
        next.documents = rows.length;
        next.expiring = rows.filter((d) => {
          const left = days(d.expires_at);
          return left !== null && left <= 60;
        }).length;
      }),
       read<{ profiles: any[] }>(t.profiles, "/api/v1/profiles", (r) => {
         const rows = r.profiles || [];
         next.profiles = rows.length;
         next.pendingVerification = rows.filter(
           (p) => p.status !== "verified").length;
       }),
       read<{ cases: any[] }>(t.cases, "/api/v1/cases",
         (r) => { next.cases = (r.cases || []).length; })],
      [read<{ batches: any[] }>(t.incomingCaptures, "/api/v1/mobile/incoming",
         (r) => { next.captures = (r.batches || []).length; }),
       read<{ jobs: JobRow[] }>(t.jobs, "/api/v1/system/jobs",
         (r) => setJobs(r.jobs || [])),
       read<{ events: AuditRow[] }>(t.recentActivity, "/api/v1/system/audit",
         (r) => setActivity((r.events || []).slice(0, 8)))],
    ];
    for (const batch of batches) {
      await Promise.all(batch.map((start) => start()));
    }

    setCounts(next);
    setUnreadable(failed);
    setBusy(false);
  };

  useEffect(() => { void load(); }, []);

  const running = (jobs ?? []).filter(
    (j) => j.status === "running" || j.status === "queued");
  const failedJobs = (jobs ?? []).filter((j) => j.status === "failed");

  /* Each card is a button because section 8 requires a card that implies
     navigation to perform it. A card with nothing to open stays a div. */
  const card = (label: string, value: number | null, to?: View,
                hint?: string) => {
    const body = <>
      <span className="stat-value">{value === null ? "\u2014" : value}</span>
      <span className="stat-label">{label}</span>
      {value === null && <span className="tagline">{t.notReadable}</span>}
      {hint && <span className="tagline">{hint}</span>}
    </>;
    if (!to || value === null) {
      return <div className="stat" key={label}>{body}</div>;
    }
    return (
      <button className="stat" key={label} onClick={() => setView(to)}
        aria-label={`${label}: ${value} \u2014 ${t.openWorkspace}`}>
        {body}
      </button>
    );
  };

  return (
    <div className="stack">
      <div className="page-head">
        <h2>{t.dashboard}</h2>
        <div className="controls">
          <button className="btn-sm" onClick={() => void load()}
            disabled={busy}>{t.refresh}</button>
        </div>
      </div>

      {unreadable.length > 0 && (
        <p className="warning" role="status">
          {t.notReadable}: {unreadable.join(", ")}
        </p>)}

      <section className="stats" aria-label={t.systemStatus}>
        {card(t.documents, counts.documents, "documents")}
        {card(t.profiles, counts.profiles, "profiles")}
        {card(t.cases, counts.cases, "cases")}
        {card(t.pendingVerification, counts.pendingVerification, "profiles")}
        {card(t.expiringDocuments, counts.expiring, "documents")}
        {card(t.incomingCaptures, counts.captures, "devices")}
        {card(t.runningJobs, jobs === null ? null : running.length, "jobs")}
        {card(t.failedJobs, jobs === null ? null : failedJobs.length, "jobs")}
      </section>

      <div className="split">
        <section className="panel">
          <h3>{t.runningJobs}</h3>
          {jobs === null && <p className="muted">{t.loading}</p>}
          {jobs !== null && running.length === 0 && (
            <p className="empty">{t.noJobs}</p>)}
          {running.map((j) => (
            <div className="row spread" key={j.id}>
              <span>{j.type}</span>
              <progress max={100} value={j.progress} />
              <span className={`status status-${j.status}`}>{j.status}</span>
            </div>))}
          {failedJobs.length > 0 && (
            <p className="error" role="status">
              {t.failedJobs}: {failedJobs.length}{" "}
              <button className="button-link"
                onClick={() => setView("jobs")}>{t.openWorkspace}</button>
            </p>)}
        </section>

        <section className="panel">
          <h3>{t.recentActivity}</h3>
          {activity === null && <p className="muted">{t.loading}</p>}
          {activity !== null && activity.length === 0 && (
            <p className="empty">{t.noActivity}</p>)}
          {activity !== null && activity.length > 0 && (
            <div className="table-wrap"><table>
              <thead><tr>
                <th>{t.action}</th><th>{t.object}</th><th>{t.created}</th>
              </tr></thead>
              <tbody>{activity.map((e) => (
                <tr key={e.id}>
                  <td>{e.action}</td>
                  <td>{e.object_type}</td>
                  <td>{new Date(e.created_at).toLocaleString()}</td>
                </tr>))}</tbody>
            </table></div>)}
          <button className="button-link"
            onClick={() => setView("audit")}>{t.openWorkspace}</button>
        </section>
      </div>

      <section className="panel">
        <h3>{t.quickActions}</h3>
        <div className="controls">
          <button className="primary"
            onClick={() => setView("scan")}>{t.scanAdd}</button>
          <button onClick={() => setView("ocr")}>{t.extractCopy}</button>
          <button onClick={() => setView("pdf")}>{t.pdfTools}</button>
          <button onClick={() => setView("forms")}>{t.fillForm}</button>
          <button onClick={() => setView("devices")}>{t.devices}</button>
        </div>
      </section>

      <section className="panel">
        <h3>{t.systemInfo}</h3>
        {info ? <p className="muted">
          {t.appName} {info.version} · {t.encryption}:{" "}
          {info.encryption.database_mode}
        </p> : <p className="muted">{t.loading}</p>}
      </section>
    </div>
  );
}
