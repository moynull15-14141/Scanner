import { useEffect, useMemo, useState } from "react";
import { api } from "./api";
import type { Strings } from "./i18n";

/**
 * Phase G -- the case workspace.
 *
 * What was here was a demonstration wearing a workspace's clothes.
 * "Create case" posted a case whose title defaulted to "Synthetic case",
 * whose assignee was the literal string "Synthetic Admin", whose due date
 * was 2027-01-15, and whose checklist was two items typed into the source
 * ("Passport copy", reviewed; "Application form", missing). "Resolve
 * missing items" marked every item with any evidence as reviewed in one
 * click, which is the opposite of review. Three further panels --
 * Templates, Batch multi-select and Administration -- were bolted onto the
 * bottom of this file and duplicated, badly, what the Templates, Batch and
 * Sharing workspaces do: one of them created a user called "operator1"
 * with a password typed into the frontend source. They are gone. The
 * navigation reaches the real workspaces.
 *
 * Every value below is typed by the operator or read from the server.
 */

interface ChecklistItem {
  item: string; state?: string; done?: boolean;
  evidence_document_id?: string; evidence_field?: string;
}
interface CaseItem {
  id: string; title: string; status: string; priority: string;
  assignee: string; due_date: string; progress_percent: number;
  checklist: ChecklistItem[];
  subjects: { profile_id: string; role: string }[];
  document_ids: string[]; notes: { text: string }[];
  activity: { event: string }[];
  missing?: ChecklistItem[];
}
interface ChecklistTemplate {
  id: string; name: string; purpose: string; version: number;
  items: ChecklistItem[];
}

const PRIORITIES = ["low", "normal", "high"];
const STATUSES = ["open", "in_progress", "blocked", "closed"];

export default function Cases({ t }: { t: Strings }) {
  const [cases, setCases] = useState<CaseItem[] | null>(null);
  const [profiles, setProfiles] = useState<
    { id: string; display_name: string }[]>([]);
  const [docs, setDocs] = useState<{ id: string; title: string }[]>([]);
  const [templates, setTemplates] = useState<ChecklistTemplate[]>([]);
  const [openId, setOpenId] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");

  const [draft, setDraft] = useState({
    title: "", profile_id: "", priority: "normal", assignee: "",
    due_date: "", template_id: "", document_ids: [] as string[],
  });

  const load = async () => {
    try {
      const [c, p, d, tpl] = await Promise.all([
        api<{ cases: CaseItem[] }>("/api/v1/cases"),
        api<{ profiles: any[] }>("/api/v1/profiles"),
        api<{ documents: any[] }>("/api/v1/documents"),
        api<{ templates: ChecklistTemplate[] }>("/api/v1/cases/templates"),
      ]);
      setCases(c.cases || []);
      setProfiles(p.profiles || []);
      setDocs(d.documents || []);
      setTemplates(tpl.templates || []);
      setError("");
    } catch (e) { setError(String((e as Error).message)); setCases([]); }
  };
  useEffect(() => { void load(); }, []);

  const create = async () => {
    if (!draft.title.trim()) return;
    setError(""); setStatus("");
    const template = templates.find((x) => x.id === draft.template_id);
    try {
      const created = await api<CaseItem>("/api/v1/cases", {
        method: "POST", body: JSON.stringify({
          title: draft.title.trim(),
          profile_id: draft.profile_id,
          document_ids: draft.document_ids,
          subjects: draft.profile_id
            ? [{ profile_id: draft.profile_id, role: "primary" }] : [],
          priority: draft.priority,
          assignee: draft.assignee,
          due_date: draft.due_date,
          status: "open",
          // An empty checklist is honest. The previous version invented
          // two items so the progress bar would have something to show.
          checklist: (template?.items ?? []).map((i) => ({
            item: i.item, state: "missing", done: false })),
          notes: [],
        }) });
      setStatus(`${created.title}`);
      setOpenId(created.id);
      setDraft({ title: "", profile_id: "", priority: "normal", assignee: "",
                 due_date: "", template_id: "", document_ids: [] });
      await load();
    } catch (e) { setError(String((e as Error).message)); }
  };

  /** Save a case back. Every field is sent as it currently stands: the
   *  endpoint replaces the whole case, so sending a subset would erase
   *  the rest. */
  const patch = async (c: CaseItem, changes: Partial<CaseItem>) => {
    setError("");
    const next = { ...c, ...changes };
    try {
      await api(`/api/v1/cases/${c.id}`, {
        method: "PATCH", body: JSON.stringify({
          title: next.title, profile_id: next.subjects[0]?.profile_id || "",
          document_ids: next.document_ids, subjects: next.subjects,
          priority: next.priority, assignee: next.assignee,
          due_date: next.due_date, status: next.status,
          notes: next.notes, checklist: next.checklist }) });
      await load();
    } catch (e) { setError(String((e as Error).message)); }
  };

  /* One item at a time, with the operator saying which one. The old
     "Resolve missing items" button marked everything with any evidence
     attached as reviewed in a single click. */
  const markItem = async (c: CaseItem, index: number, state: string) =>
    patch(c, { checklist: c.checklist.map(
      (i, n) => (n === index ? { ...i, state, done: state === "reviewed" } : i)) });

  const addItem = async (c: CaseItem, text: string) =>
    patch(c, { checklist: [...c.checklist,
      { item: text, state: "missing", done: false }] });

  const addNote = async (c: CaseItem, text: string) =>
    patch(c, { notes: [...c.notes, { text }] });

  /* Preview first, then confirm: the endpoint returns a manifest without
     confirmed, and only writes the encrypted package with it. */
  const [preview, setPreview] = useState<any | null>(null);
  const buildPackage = async (c: CaseItem, format: string,
                             confirmed: boolean) => {
    setError(""); setStatus("");
    const subject = c.subjects[0]?.profile_id || "";
    const items = c.document_ids.map((id) => (
      { document_id: id, profile_id: subject }));
    if (!items.length) { setError(t.noDocuments); return; }
    try {
      const r: any = await api(`/api/v1/cases/${c.id}/package`, {
        method: "POST",
        body: JSON.stringify({ items, format, confirmed }) });
      if (confirmed) {
        setPreview(null);
        setStatus(`${t.savedShort}: ${r.document_id}`);
      } else {
        setPreview({ ...r, case_id: c.id, format });
      }
    } catch (e) { setError(String((e as Error).message)); }
  };

  const shown = useMemo(() => (cases ?? []).filter(
    (c) => statusFilter === "all" || c.status === statusFilter), 
    [cases, statusFilter]);
  const open = shown.find((c) => c.id === openId) ?? null;

  return (
    <div className="stack">
      <div className="page-head">
        <h2>{t.cases}</h2>
        <div className="controls">
          <label>{t.status}
            <select value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}>
              <option value="all">{t.all}</option>
              {STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}
            </select></label>
          <button className="btn-sm" onClick={() => void load()}>
            {t.refresh}</button>
        </div>
      </div>

      {error && <p className="error" role="alert">{error}</p>}
      {status && <p className="ok" role="status">{status}</p>}

      <section className="panel">
        <h3>{t.createCase}</h3>
        <form className="controls" onSubmit={(e) => {
          e.preventDefault(); void create(); }}>
          <label>{t.title}
            <input name="case-title" required value={draft.title}
              onChange={(e) => setDraft({ ...draft,
                title: e.target.value })} /></label>
          <label>{t.profileName}
            <select value={draft.profile_id}
              onChange={(e) => setDraft({ ...draft,
                profile_id: e.target.value })}>
              <option value="">{t.none}</option>
              {profiles.map((p) => <option key={p.id} value={p.id}>
                {p.display_name}</option>)}
            </select></label>
          <label>{t.priority}
            <select value={draft.priority}
              onChange={(e) => setDraft({ ...draft,
                priority: e.target.value })}>
              {PRIORITIES.map((p) => <option key={p} value={p}>{p}</option>)}
            </select></label>
          <label>{t.assignee}
            <input value={draft.assignee}
              onChange={(e) => setDraft({ ...draft,
                assignee: e.target.value })} /></label>
          <label>{t.dueDate}
            <input type="date" value={draft.due_date}
              onChange={(e) => setDraft({ ...draft,
                due_date: e.target.value })} /></label>
          <label>{t.checklistTemplate}
            <select value={draft.template_id}
              onChange={(e) => setDraft({ ...draft,
                template_id: e.target.value })}>
              <option value="">{t.none}</option>
              {templates.map((x) => <option key={x.id} value={x.id}>
                {x.name} v{x.version}</option>)}
            </select></label>
          <button className="primary btn-sm" type="submit"
            data-act="create-case"
            disabled={!draft.title.trim()}>{t.create}</button>
        </form>
        {templates.length === 0 && (
          <p className="tagline">{t.noChecklistTemplates}</p>)}
      </section>

      <div className="split">
        <section className="panel">
          <h3>{t.cases}</h3>
          {cases === null && <p className="muted">{t.loading}</p>}
          {cases !== null && shown.length === 0 && (
            <p className="empty">{t.noResults}</p>)}
          {shown.length > 0 && <div className="table-wrap"><table>
            <thead><tr><th>{t.title}</th><th>{t.status}</th>
              <th>{t.priority}</th><th>{t.progress}</th></tr></thead>
            <tbody>{shown.map((c) => (
              <tr key={c.id} className={c.id === openId ? "selected" : ""}>
                <td><button className="button-link"
                  onClick={() => setOpenId(c.id)}>{c.title}</button></td>
                <td><span className={`status status-${c.status}`}>
                  {c.status}</span></td>
                <td>{c.priority}</td>
                <td><progress max={100} value={c.progress_percent} />{" "}
                  {c.progress_percent}%</td>
              </tr>))}</tbody>
          </table></div>}
        </section>

        <section className="panel">
          <h3>{open ? open.title : t.none}</h3>
          {!open && <p className="empty">{t.selectCase}</p>}
          {open && <>
            <div className="controls">
              <label>{t.status}
                <select value={open.status}
                  onChange={(e) => void patch(open,
                    { status: e.target.value })}>
                  {STATUSES.map((s) => (
                    <option key={s} value={s}>{s}</option>))}
                </select></label>
              <label>{t.priority}
                <select value={open.priority}
                  onChange={(e) => void patch(open,
                    { priority: e.target.value })}>
                  {PRIORITIES.map((p) => (
                    <option key={p} value={p}>{p}</option>))}
                </select></label>
            </div>
            <p className="tagline">{t.assignee}: {open.assignee || "\u2014"}
              {" \u00b7 "}{t.dueDate}: {open.due_date || "\u2014"}</p>

            <h4>{t.checklist}</h4>
            {open.checklist.length === 0 && (
              <p className="empty">{t.noChecklistItems}</p>)}
            {open.checklist.map((i, n) => (
              <div className="row spread" key={`${i.item}-${n}`}>
                <span>{i.item}</span>
                <span className={`badge ${i.done ? "ok" : "warn"}`}>
                  {i.state || (i.done ? "reviewed" : "missing")}</span>
                <span className="btn-group">
                  <button className="btn-sm"
                    onClick={() => void markItem(open, n, "reviewed")}>
                    {t.markReviewed}</button>
                  <button className="btn-sm"
                    onClick={() => void markItem(open, n, "missing")}>
                    {t.markMissing}</button>
                </span>
              </div>))}
            <form className="controls" onSubmit={(e) => {
              e.preventDefault();
              const input = (e.currentTarget
                .elements.namedItem("item") as HTMLInputElement);
              if (input.value.trim()) {
                void addItem(open, input.value.trim());
                input.value = "";
              }
            }}>
              <label>{t.checklistItem}<input name="item" /></label>
              <button className="btn-sm" type="submit">{t.addItem}</button>
            </form>

            <h4>{t.notes}</h4>
            {open.notes.map((n, i) => <p key={i} className="muted">{n.text}</p>)}
            <form className="controls" onSubmit={(e) => {
              e.preventDefault();
              const input = (e.currentTarget
                .elements.namedItem("note") as HTMLInputElement);
              if (input.value.trim()) {
                void addNote(open, input.value.trim());
                input.value = "";
              }
            }}>
              <label>{t.note}<input name="note" /></label>
              <button className="btn-sm" type="submit">{t.addNote}</button>
            </form>

            <h4>{t.exportPackage}</h4>
            <p className="tagline">
              {open.document_ids.length} {t.documents}
              {open.document_ids.length === 0 ? ` \u2014 ${t.noDocuments}` : ""}
            </p>
            <div className="controls">
              <button className="btn-sm" disabled={!open.document_ids.length}
                onClick={() => void buildPackage(open, "zip", false)}>
                {t.preview} (ZIP)</button>
              <button className="btn-sm" disabled={!open.document_ids.length}
                onClick={() => void buildPackage(open, "pdf", false)}>
                {t.preview} (PDF)</button>
            </div>
            {preview?.case_id === open.id && <div className="preview">
              <p className="tagline">{t.preview}: {preview.format}{" \u00b7 "}
                {(preview.manifest || []).length} {t.documents}</p>
              {(preview.manifest || []).map((m: any) => (
                <p key={m.order} className="muted">
                  {m.order}. {m.filename || m.document_id}</p>))}
              <div className="controls">
                <button className="primary btn-sm"
                  onClick={() => void buildPackage(open, preview.format, true)}>
                  {t.confirmSave}</button>
                <button className="btn-sm"
                  onClick={() => setPreview(null)}>{t.cancel}</button>
              </div>
            </div>}

            <h4>{t.recentActivity}</h4>
            <p className="muted">
              {open.activity.map((a) => a.event).join(", ") || t.noActivity}</p>
          </>}
        </section>
      </div>
    </div>
  );
}
