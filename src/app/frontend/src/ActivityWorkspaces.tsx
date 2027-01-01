import { useEffect, useMemo, useState } from "react";
import { api } from "./api";
import type { Strings } from "./i18n";

/**
 * Phase M -- Jobs and Audit, with filters, paging and status that come
 * from the endpoints rather than from a sentence typed at build time.
 *
 * Both endpoints cap at 100 rows server-side. That cap is stated on screen
 * instead of being hidden behind a page control that silently stops.
 */

const PAGE = 20;

interface JobRow {
  id: string; type: string; status: string;
  progress: number; created_at: string;
}
interface AuditRow {
  id: string; action: string; object_type: string;
  object_id: string; actor_user_id: string; created_at: string;
}

function usePaging<T>(rows: T[]) {
  const [page, setPage] = useState(0);
  const pages = Math.max(1, Math.ceil(rows.length / PAGE));
  const clamped = Math.min(page, pages - 1);
  const slice = rows.slice(clamped * PAGE, clamped * PAGE + PAGE);
  return { slice, page: clamped, pages, setPage };
}

function Pager({ t, page, pages, setPage, total }: {
  t: Strings; page: number; pages: number;
  setPage: (n: number) => void; total: number;
}) {
  if (total === 0) return null;
  return (
    <div className="row spread">
      <span className="muted">
        {t.showing} {page * PAGE + 1}–{Math.min(total, (page + 1) * PAGE)}
        {" / "}{total}
      </span>
      <span className="btn-group">
        <button className="btn-sm" disabled={page === 0}
          onClick={() => setPage(page - 1)}>{t.previous}</button>
        <button className="btn-sm" disabled={page + 1 >= pages}
          onClick={() => setPage(page + 1)}>{t.next}</button>
      </span>
    </div>
  );
}

/* Who may act on a job. The server is the authority -- every action here
   is refused by require_permission("jobs.create") for a viewer -- and this
   is only the interface not offering a control it knows will be refused.
   Section 7: do not display controls that have no implementation; section
   17: authorized actions. */
const MAY_ACT = new Set(["admin", "operator"]);
const CANCELLABLE = new Set(["queued", "running"]);
const RETRYABLE = new Set(["failed", "cancelled"]);

export function JobsWorkspace({ t, role }: { t: Strings; role: string }) {
  const [rows, setRows] = useState<JobRow[] | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [notice, setNotice] = useState("");
  const [status, setStatus] = useState("all");
  const [type, setType] = useState("all");

  const load = async () => {
    try {
      const r = await api<{ jobs: JobRow[] }>("/api/v1/system/jobs");
      setRows(r.jobs || []); setError("");
    } catch (e) { setError(String((e as Error).message)); setRows([]); }
  };
  useEffect(() => { void load(); }, []);

  /* Cancelling settles: the job's terminal state carries its result once
     the worker has stopped (F-SCAN-010), so the list is re-read after the
     call rather than being patched optimistically to what we hoped. */
  const act = async (id: string, what: "cancel" | "retry") => {
    setBusy(id); setError(""); setNotice("");
    try {
      /* The listing is /system/jobs; the actions live on the jobs router
         itself. Two paths, one resource -- worth naming rather than
         assuming. */
      await api(`/api/v1/jobs/${id}/${what}`, { method: "POST" });
      setNotice(what === "cancel" ? t.jobCancelled : t.jobRetryQueued);
      await load();
    } catch (e) { setError(String((e as Error).message)); }
    finally { setBusy(""); }
  };

  const mayAct = MAY_ACT.has(role);
  const all = rows ?? [];
  const statuses = useMemo(
    () => Array.from(new Set(all.map((j) => j.status))).sort(), [all]);
  const types = useMemo(
    () => Array.from(new Set(all.map((j) => j.type))).sort(), [all]);
  const filtered = all.filter(
    (j) => (status === "all" || j.status === status)
      && (type === "all" || j.type === type));
  const { slice, page, pages, setPage } = usePaging(filtered);

  return (
    <div className="stack">
      <div className="page-head">
        <h2>{t.jobs}</h2>
        <div className="controls">
          <label>{t.jobStatus}
            <select value={status} onChange={(e) => {
              setStatus(e.target.value); setPage(0); }}>
              <option value="all">{t.all}</option>
              {statuses.map((s) => <option key={s} value={s}>{s}</option>)}
            </select></label>
          <label>{t.jobType}
            <select value={type} onChange={(e) => {
              setType(e.target.value); setPage(0); }}>
              <option value="all">{t.all}</option>
              {types.map((s) => <option key={s} value={s}>{s}</option>)}
            </select></label>
          <button className="btn-sm" onClick={() => void load()}>
            {t.refresh}</button>
        </div>
      </div>

      {error && <p className="error" role="alert">{error}</p>}
      {notice && <p className="ok" role="status">{notice}</p>}
      {!mayAct && <p className="tagline">{t.jobsReadOnly}</p>}
      {rows === null && <p className="muted">{t.loading}</p>}
      {rows !== null && filtered.length === 0 && (
        <p className="empty">{t.noJobs}</p>)}

      {filtered.length > 0 && (
        <div className="table-wrap"><table>
          <thead><tr>
            <th>{t.jobType}</th><th>{t.jobStatus}</th>
            <th>{t.progress}</th><th>{t.created}</th>
            {mayAct && <th>{t.actions}</th>}
          </tr></thead>
          <tbody>{slice.map((j) => (
            <tr key={j.id}>
              <td>{j.type}</td>
              <td><span className={`status status-${j.status}`}>
                {j.status}</span></td>
              <td><progress max={100} value={j.progress} />{" "}
                {j.progress}%</td>
              <td>{new Date(j.created_at).toLocaleString()}</td>
              {mayAct && <td>
                {CANCELLABLE.has(j.status) && (
                  <button className="btn-sm" data-act="cancel-job"
                    disabled={busy === j.id}
                    onClick={() => void act(j.id, "cancel")}>
                    {t.cancelJob}</button>)}
                {RETRYABLE.has(j.status) && (
                  <button className="btn-sm" data-act="retry-job"
                    disabled={busy === j.id}
                    onClick={() => void act(j.id, "retry")}>
                    {t.retryJob}</button>)}
                {!CANCELLABLE.has(j.status) && !RETRYABLE.has(j.status) && (
                  <span className="muted">{"\u2014"}</span>)}
              </td>}
            </tr>))}</tbody>
        </table></div>)}

      <Pager t={t} page={page} pages={pages} setPage={setPage}
        total={filtered.length} />
      {all.length >= 100 && (
        <p className="tagline">{t.showing} 100 — {t.jobs}</p>)}
    </div>
  );
}

export function AuditWorkspace({ t }: { t: Strings }) {
  const [rows, setRows] = useState<AuditRow[] | null>(null);
  const [error, setError] = useState("");
  /* The action filter is applied by the server, so it reaches past the
     100-row cap instead of filtering a window that was already cut. */
  const [action, setAction] = useState("");
  const [applied, setApplied] = useState("");

  const load = async (filterValue: string) => {
    setRows(null);
    try {
      const q = filterValue
        ? `?action=${encodeURIComponent(filterValue)}` : "";
      const r = await api<{ events: AuditRow[] }>(
        `/api/v1/system/audit${q}`);
      setRows(r.events || []); setApplied(filterValue); setError("");
    } catch (e) { setError(String((e as Error).message)); setRows([]); }
  };
  useEffect(() => { void load(""); }, []);

  const all = rows ?? [];
  const { slice, page, pages, setPage } = usePaging(all);

  return (
    <div className="stack">
      <div className="page-head">
        <h2>{t.audit}</h2>
        <form className="controls" onSubmit={(e) => {
          e.preventDefault(); setPage(0); void load(action.trim()); }}>
          <label>{t.action}
            <input value={action} placeholder="document.create"
              onChange={(e) => setAction(e.target.value)} /></label>
          <button className="btn-sm" type="submit">{t.filter}</button>
          <button className="btn-sm" type="button" onClick={() => {
            setAction(""); setPage(0); void load(""); }}>{t.all}</button>
        </form>
      </div>

      {error && <p className="error" role="alert">{error}</p>}
      {rows === null && <p className="muted">{t.loading}</p>}
      {rows !== null && all.length === 0 && (
        <p className="empty">{t.noAudit}</p>)}

      {all.length > 0 && (
        <div className="table-wrap"><table>
          <thead><tr>
            <th>{t.action}</th><th>{t.object}</th>
            <th>{t.actor}</th><th>{t.created}</th>
          </tr></thead>
          <tbody>{slice.map((e) => (
            <tr key={e.id}>
              <td>{e.action}</td>
              <td>{e.object_type}{e.object_id ? ` \u00b7 ${e.object_id}` : ""}</td>
              <td>{e.actor_user_id || "\u2014"}</td>
              <td>{new Date(e.created_at).toLocaleString()}</td>
            </tr>))}</tbody>
        </table></div>)}

      <Pager t={t} page={page} pages={pages} setPage={setPage}
        total={all.length} />
      {all.length >= 100 && (
        <p className="tagline">
          {t.showing} 100{applied ? ` (${t.filter}: ${applied})` : ""}
        </p>)}
    </div>
  );
}
