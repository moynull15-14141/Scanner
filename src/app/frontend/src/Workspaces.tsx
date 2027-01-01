import { useEffect, useState } from "react";
import { api } from "./api";
import type { Strings } from "./i18n";
import MobileCapture from "./MobileCapture";

/**
 * Phase I -- real template and batch management (F-UX-004).
 *
 * What was here was two demonstrations. "Create template" posted a fixed
 * "Service letter" whose body was typed into the source, including a
 * `{{secret_note}}` placeholder that existed only to show that blocked
 * placeholders are blocked. "Run batch" created a brand new recipe called
 * "Compress batch" on every single click, because there was no endpoint
 * that could list the recipes a workspace already had. Both clicked, both
 * returned 201, and neither let an operator manage anything.
 */
export function TemplatesWorkspace({ t }: { t: Strings }) {
  const [templates, setTemplates] = useState<any[]>([]);
  const [query, setQuery] = useState("");
  const [editing, setEditing] = useState<any | null>(null);
  const [profiles, setProfiles] = useState<any[]>([]);
  const [profileId, setProfileId] = useState("");
  const [preview, setPreview] = useState<any | null>(null);
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");

  const load = () => api<{ templates: any[] }>("/api/v1/templates")
    .then((r) => setTemplates(r.templates || []))
    .catch((e: Error) => setError(String(e.message)));

  useEffect(() => {
    void load();
    api<{ profiles: any[] }>("/api/v1/profiles")
      .then((r) => setProfiles(r.profiles || [])).catch(() => undefined);
  }, []);

  const blank = { name: "", body_en: "", body_bn: "" };

  const open = async (id: string) => {
    setPreview(null); setStatus(""); setError("");
    try { setEditing(await api(`/api/v1/templates/${id}`)); }
    catch (e) { setError(String((e as Error).message)); }
  };

  /* Saving always creates the next version: the endpoint versions by name
     and nothing here can overwrite a body that a generated document was
     produced from. */
  const save = async () => {
    if (!editing?.name?.trim()) return;
    setError("");
    try {
      const r: any = await api("/api/v1/templates", {
        method: "POST", body: JSON.stringify({
          name: editing.name, body_en: editing.body_en || "",
          body_bn: editing.body_bn || "" }) });
      setStatus(`${r.name} v${r.version}`);
      setEditing({ ...editing, id: r.id, version: r.version,
                   placeholders: r.placeholders });
      await load();
    } catch (e) { setError(String((e as Error).message)); }
  };

  /* Preview first, always: the endpoint only writes a document when
     `confirmed` is true, and an unverified placeholder refuses the
     confirmed call rather than filling a blank. */
  const runPreview = async (confirmed: boolean) => {
    if (!editing?.id || !profileId) return;
    setError("");
    try {
      const r: any = await api(`/api/v1/templates/${editing.id}/render`, {
        method: "POST", body: JSON.stringify({
          profile_id: profileId, language: "en", confirmed }) });
      setPreview(r);
      if (!r.preview) setStatus(`${t.savedShort}: ${r.document_id}`);
    } catch (e) { setError(String((e as Error).message)); }
  };

  const shown = templates.filter((x) => !query
    || String(x.name).toLowerCase().includes(query.toLowerCase()));

  return (<div className="stack">
    <div className="page-head">
      <h2>{t.templates}</h2>
      <div className="controls">
        <label>{t.searchTemplates}
          <input value={query} onChange={(e) => setQuery(e.target.value)} />
        </label>
        <button className="primary btn-sm" onClick={() => {
          setEditing({ ...blank }); setPreview(null); }}>
          {t.newTemplate}</button>
        <button className="btn-sm" onClick={() => void load()}>
          {t.refresh}</button>
      </div>
    </div>

    {error && <p className="error" role="alert">{error}</p>}
    {status && <p className="ok" role="status">{status}</p>}
    <p className="tagline">{t.templateHelp}</p>

    <div className="split">
      <section className="panel">
        <h3>{t.templates}</h3>
        {shown.length === 0 && <p className="empty">{t.noTemplates}</p>}
        {shown.length > 0 && <div className="table-wrap"><table>
          <thead><tr><th>{t.name}</th><th>{t.version}</th>
            <th>{t.placeholders}</th><th>{t.actions}</th></tr></thead>
          <tbody>{shown.map((x) => (
            <tr key={x.id}>
              <td>{x.name}</td><td>v{x.version}</td>
              <td>{(x.placeholders || []).join(", ") || "\u2014"}</td>
              <td><button className="btn-sm"
                onClick={() => void open(x.id)}>{t.edit}</button></td>
            </tr>))}</tbody>
        </table></div>}
      </section>

      <section className="panel">
        <h3>{editing?.id ? t.edit : t.newTemplate}</h3>
        {!editing && <p className="empty">{t.none}</p>}
        {editing && <>
          <label>{t.templateName}
            <input name="template-name" value={editing.name}
              onChange={(e) => setEditing({ ...editing,
                name: e.target.value })} /></label>
          <label>{t.templateBodyEn}
            <textarea name="template-body-en" rows={6}
              value={editing.body_en || ""}
              onChange={(e) => setEditing({ ...editing,
                body_en: e.target.value })} /></label>
          <label>{t.templateBodyBn}
            <textarea rows={6} value={editing.body_bn || ""}
              onChange={(e) => setEditing({ ...editing,
                body_bn: e.target.value })} /></label>
          {editing.placeholders && <p className="tagline">
            {t.placeholders}: {editing.placeholders.join(", ") || "\u2014"}
          </p>}
          <div className="controls">
            <button className="primary btn-sm" onClick={() => void save()}
              disabled={!editing.name?.trim()}>
              {t.saveAsNewVersion}</button>
          </div>

          {editing.id && <>
            <h4>{t.generateDocument}</h4>
            <label>{t.profileName}
              <select value={profileId}
                onChange={(e) => setProfileId(e.target.value)}>
                <option value="">{t.none}</option>
                {profiles.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.display_name} ({p.status})</option>))}
              </select></label>
            <div className="controls">
              <button className="btn-sm" disabled={!profileId}
                onClick={() => void runPreview(false)}>{t.preview}</button>
              <button className="primary btn-sm"
                disabled={!profileId || !preview || !preview.preview
                  || (preview.blocked_unverified || []).length > 0}
                onClick={() => void runPreview(true)}>
                {t.generateDocument}</button>
            </div>
            {preview && <div className="preview">
              <pre>{preview.text}</pre>
              {(preview.blocked_unverified || []).length > 0 && (
                <p className="warning" role="status">
                  {t.missingRequired}:{" "}
                  {preview.blocked_unverified.join(", ")}</p>)}
            </div>}
          </>}
        </>}
      </section>
    </div>
  </div>);
}

export function BatchWorkspace({ t }: { t: Strings }) {
  const [docs, setDocs] = useState<any[]>([]);
  const [recipes, setRecipes] = useState<any[]>([]);
  const [recipeId, setRecipeId] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [jobIds, setJobIds] = useState<string[]>([]);
  const [jobs, setJobs] = useState<any[]>([]);
  const [newRecipe, setNewRecipe] = useState({ name: "", steps: ["ocr"] });
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");

  const loadRecipes = () => api<{ recipes: any[] }>("/api/v1/templates/recipes")
    .then((r) => setRecipes(r.recipes || []))
    .catch((e: Error) => setError(String(e.message)));

  useEffect(() => {
    api<{ documents: any[] }>("/api/v1/documents")
      .then((r) => setDocs(r.documents || []))
      .catch((e: Error) => setError(String(e.message)));
    void loadRecipes();
  }, []);

  /* Per-item progress comes from the shared job list. No second job engine
     was created for this screen, as section 13 requires. */
  useEffect(() => {
    if (!jobIds.length) return;
    const poll = async () => {
      try {
        const r = await api<{ jobs: any[] }>("/api/v1/system/jobs");
        setJobs((r.jobs || []).filter((j) => jobIds.includes(j.id)));
      } catch { /* the list is refreshed on the next tick */ }
    };
    void poll();
    const handle = window.setInterval(poll, 2000);
    return () => window.clearInterval(handle);
  }, [jobIds.join(",")]);

  const createRecipe = async () => {
    if (!newRecipe.name.trim()) return;
    setError("");
    try {
      const r: any = await api("/api/v1/templates/recipes", {
        method: "POST", body: JSON.stringify({
          name: newRecipe.name,
          steps: newRecipe.steps.map((operation) => ({ operation })) }) });
      setRecipeId(r.id); setNewRecipe({ name: "", steps: ["ocr"] });
      await loadRecipes();
    } catch (e) { setError(String((e as Error).message)); }
  };

  const run = async () => {
    setError(""); setStatus("");
    try {
      const batch: any = await api("/api/v1/templates/batch", {
        method: "POST", body: JSON.stringify({
          recipe_id: recipeId, document_ids: selected }) });
      setJobIds(batch.job_ids || []);
      setStatus(`${(batch.job_ids || []).length}`);
    } catch (e) { setError(String((e as Error).message)); }
  };

  const done = jobs.filter((j) => j.status === "succeeded").length;
  const failed = jobs.filter((j) => j.status === "failed").length;

  return (<div className="stack">
    <div className="page-head"><h2>{t.batchWorkflows}</h2>
      <div className="controls">
        <button className="btn-sm" onClick={() => void loadRecipes()}>
          {t.refresh}</button></div>
    </div>
    {error && <p className="error" role="alert">{error}</p>}

    <div className="split">
      <section className="panel">
        <h3>{t.selectDocuments}</h3>
        {docs.length === 0 && <p className="empty">{t.noDocumentsToBatch}</p>}
        {docs.map((d) => <label key={d.id} className="row">
          <input type="checkbox" checked={selected.includes(d.id)}
            onChange={(e) => setSelected(e.target.checked
              ? [...selected, d.id] : selected.filter((x) => x !== d.id))} />
          <span>{d.title}</span></label>)}
      </section>

      <section className="panel">
        <h3>{t.recipe}</h3>
        <label>{t.recipe}
          <select value={recipeId}
            onChange={(e) => setRecipeId(e.target.value)}>
            <option value="">{t.none}</option>
            {recipes.map((r) => <option key={r.id} value={r.id}>
              {r.name} v{r.version} ({(r.steps || [])
                .map((x: any) => x.operation).join(" \u2192 ")})</option>)}
          </select></label>

        <h4>{t.create}</h4>
        <label>{t.name}
          <input value={newRecipe.name} onChange={(e) =>
            setNewRecipe({ ...newRecipe, name: e.target.value })} /></label>
        <label>{t.operation}
          <select value={newRecipe.steps[newRecipe.steps.length - 1]}
            onChange={(e) => setNewRecipe({ ...newRecipe,
              steps: [...newRecipe.steps.slice(0, -1), e.target.value] })}>
            <option value="ocr">ocr</option>
            <option value="pdf_compress">pdf_compress</option>
          </select></label>
        <div className="controls">
          <button className="btn-sm" onClick={() => setNewRecipe({
            ...newRecipe, steps: [...newRecipe.steps, "ocr"] })}>
            {t.addStep}</button>
          <button className="btn-sm" onClick={() => void createRecipe()}
            disabled={!newRecipe.name.trim()}>{t.create}</button>
        </div>
        <p className="tagline">{newRecipe.steps.join(" \u2192 ")}</p>

        <div className="controls">
          <button className="primary" onClick={() => void run()}
            disabled={!selected.length || !recipeId}>{t.runBatch}</button>
        </div>
        {status && <p className="ok" role="status">
          {t.runBatch}: {status}</p>}
      </section>
    </div>

    {jobIds.length > 0 && <section className="panel">
      <h3>{t.perItemProgress}</h3>
      <p className="muted">{done} / {jobIds.length}
        {failed > 0 ? ` \u00b7 ${t.failedJobs}: ${failed}` : ""}</p>
      {failed > 0 && done > 0 && (
        <p className="warning" role="status">{t.partialSuccess}</p>)}
      <div className="table-wrap"><table>
        <thead><tr><th>{t.jobType}</th><th>{t.jobStatus}</th>
          <th>{t.progress}</th></tr></thead>
        <tbody>{jobs.map((j) => (
          <tr key={j.id}><td>{j.type}</td>
            <td><span className={`status status-${j.status}`}>
              {j.status}</span></td>
            <td><progress max={100} value={j.progress} /></td></tr>))}
        </tbody></table></div>
    </section>}
  </div>);
}

export function SharingWorkspace({ t }: { t: Strings }) {
  const [collections, setCollections] = useState<any[]>([]);
  const [title, setTitle] = useState("");
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");

  const load = () => api<{ collections: any[] }>("/api/v1/admin/collections")
    .then((r) => setCollections(r.collections || []))
    .catch((e: Error) => setError(String(e.message)));
  useEffect(() => { void load(); }, []);

  /* The title used to be the literal string "Document request", typed into
     the source. An operator could not say what they were collecting. */
  const create = async () => {
    if (!title.trim()) return;
    setError("");
    try {
      const row: any = await api("/api/v1/admin/collections", {
        method: "POST", body: JSON.stringify({ title: title.trim() }) });
      setStatus(`${t.createCollection}: ${row.id}`);
      setTitle(""); await load();
    } catch (e) { setError(String((e as Error).message)); }
  };

  const review = async (id: string, action: string) => {
    setError("");
    try {
      await api(`/api/v1/admin/collections/${id}/review?action=${action}`,
        { method: "POST" });
      setStatus(t.remainsUnverified); await load();
    } catch (e) { setError(String((e as Error).message)); }
  };

  return (<div className="stack">
    <div className="page-head"><h2>{t.sharingCollection}</h2>
      <div className="controls">
        <button className="btn-sm" onClick={() => void load()}>
          {t.refresh}</button></div>
    </div>
    {error && <p className="error" role="alert">{error}</p>}
    {status && <p className="ok" role="status">{status}</p>}

    <section className="panel">
      <h3>{t.createCollection}</h3>
      <form className="controls" onSubmit={(e) => {
        e.preventDefault(); void create(); }}>
        <label>{t.collectionTitle}
          <input value={title} required
            onChange={(e) => setTitle(e.target.value)} /></label>
        <button className="primary btn-sm" type="submit"
          disabled={!title.trim()}>{t.create}</button>
      </form>
      <p className="tagline">{t.remainsUnverified}</p>
    </section>

    <section className="panel">
      <h3>{t.sharingCollection}</h3>
      {collections.length === 0 && <p className="empty">{t.noCollections}</p>}
      {collections.length > 0 && <div className="table-wrap"><table>
        <thead><tr><th>{t.title}</th><th>{t.status}</th>
          <th>{t.actions}</th></tr></thead>
        <tbody>{collections.map((c) => (
          <tr key={c.id}><td>{c.title}</td>
            <td><span className={`status status-${c.status}`}>
              {c.status}</span></td>
            <td>{c.status === "received_pending_review" ? <span
              className="btn-group">
              <button className="btn-sm"
                onClick={() => void review(c.id, "accept")}>
                {t.accept}</button>
              <button className="btn-sm btn-danger"
                onClick={() => void review(c.id, "reject")}>
                {t.reject}</button>
            </span> : <span className="muted">—</span>}</td>
          </tr>))}</tbody>
      </table></div>}
    </section>
  </div>);
}

/**
 * Device diagnostics and controls (REC-07 section 8, F-UX-003).
 *
 * What was here before was a list of four sentences written at build time:
 * "hardware verified: no", "Environment-blocked: desktop Chrome/Edge
 * validation pending (PH-12.05)", "Source-only: Windows UIA validation
 * pending (PH-12.05)". None of them was measured. They were accurate when
 * they were typed and would have stayed on the screen unchanged if a
 * scanner had been plugged in, if the extension had been installed, or if
 * any of it had broken -- which is what section 8 means by a fabricated
 * health indicator.
 *
 * Every state below is read from an endpoint that measures it, and where
 * something genuinely is not measured here, it says that instead of
 * guessing.
 */
const DIAGNOSTIC_KEYS: Record<string, keyof Strings> = {
  connected: "stateConnected", available: "stateAvailable",
  busy: "stateBusy", offline: "stateOffline",
  unsupported: "stateUnsupported",
  not_configured: "stateNotConfigured",
  permission_required: "statePermissionRequired",
  environment_blocked: "stateEnvironmentBlocked",
  hardware_unverified: "stateHardwareUnverified",
};

/** One dictionary lookup, or the raw status when the server sends a state
 *  this build does not know a word for. Showing the raw value is better
 *  than showing nothing: an unknown state is information. */
function diagnostic(t: Strings, status: string): string {
  const key = DIAGNOSTIC_KEYS[status];
  return key ? t[key] : status;
}

function tone(status: string) {
  if (status === "connected" || status === "available") return "ok";
  if (status === "unsupported" || status === "offline") return "error";
  return "warning";
}

export function DevicesWorkspace({ t }: { t: Strings }) {
  const [scanner, setScanner] = useState<any>(null);
  const [mobile, setMobile] = useState<any>(null);
  const [error, setError] = useState("");

  const load = () => Promise.all([
    api("/api/v1/scanner/devices"),
    api("/api/v1/mobile/lan"),
  ]).then(([s, m]: any[]) => { setScanner(s); setMobile(m); setError(""); })
    .catch((e: Error) => setError(String(e.message)));

  useEffect(() => { void load(); }, []);

  const adapters: any[] = scanner?.adapters ?? [];
  const found: any[] = scanner?.devices ?? [];

  return (<div className="stack">
    <div className="page-head"><h2>{t.devices}</h2>
      <div className="controls">
        <button className="btn-sm" onClick={() => void load()}>
          {t.recheckDevices}</button>
      </div>
    </div>
    {error && <p className="error" role="alert">{error}</p>}
    <div className="stats">
      {adapters.map((a: any) => (
        <div className="stat" key={a.adapter}>
          <b>{a.adapter === "wia" ? t.scannerWindows
            : a.adapter === "twain" ? t.scannerTwain
            : t.scannerTestDevice}</b>{" "}
          <span className={`badge ${tone(a.status)}`}>
            {diagnostic(t, a.status)}
          </span>
          <p>{a.devices} {t.devicesFound}</p>
          {a.detail && <p className="tagline">{a.detail}</p>}
        </div>))}
      <div className="stat"><b>{t.mobileCaptureTitle}</b>{" "}
        <span className={`badge ${tone(mobile?.status ?? "not_configured")}`}>
          {diagnostic(t, mobile?.status ?? "not_configured")}
        </span>
        <p>{mobile?.enabled
          ? `${t.listeningOn} ${mobile.base_url}`
          : (mobile?.detail ?? t.off)}</p>
      </div>
      <div className="stat"><b>{t.browserExtension}</b>{" "}
        <span className="badge">{t.stateNotMeasuredHere}</span>
        <p className="tagline">{t.extensionNotMeasured}</p>
      </div>
      <div className="stat"><b>{t.desktopCompanion}</b>{" "}
        <span className="badge">{t.stateNotMeasuredHere}</span>
        <p className="tagline">{t.companionNotMeasured}</p>
      </div>
    </div>
    {found.length > 0 && (
      <p className={found.some((d: any) => d.hardware) ? "ok" : "warning"}
         role="status">
        {found.some((d: any) => d.hardware)
          ? t.realScannerConnected
          : t.noRealScanner}
      </p>)}
    <MobileCapture t={t} /></div>);
}

