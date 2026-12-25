import { useEffect, useState } from "react";
import { api } from "./api";

interface CaseItem {
  id: string; title: string; status: string; priority: string;
  assignee: string; due_date: string; progress_percent: number;
  checklist: { item: string; state?: string; done?: boolean }[];
  subjects: { profile_id: string; role: string }[];
  document_ids: string[]; notes: { text: string }[];
  activity: { event: string }[];
}

export default function Cases() {
  const [cases, setCases] = useState<CaseItem[]>([]);
  const [profiles, setProfiles] = useState<{ id: string; display_name: string }[]>([]);
  const [docs, setDocs] = useState<{ id: string; title: string }[]>([]);
  const [title, setTitle] = useState("Synthetic case");
  const [profileId, setProfileId] = useState("");
  const [docId, setDocId] = useState("");
  const [status, setStatus] = useState("");

  const load = async () => {
    setCases(((await api("/api/v1/cases")) as any).cases);
    setProfiles(((await api("/api/v1/profiles")) as any).profiles || []);
    setDocs(((await api("/api/v1/documents")) as any).documents || []);
  };
  useEffect(() => { load().catch((e) => setStatus(String(e))); }, []);

  const create = async () => {
    await api("/api/v1/cases", { method: "POST", body: JSON.stringify({
      title, profile_id: profileId, document_ids: docId ? [docId] : [],
      subjects: profileId ? [{ profile_id: profileId, role: "primary" }] : [],
      priority: "high", assignee: "Synthetic Admin", due_date: "2027-01-15",
      checklist: [{ item: "Passport copy", state: "reviewed", done: true },
                  { item: "Application form", state: "missing" }],
      notes: [{ text: "Synthetic case note" }],
    }) });
    setStatus("Case created / কেস তৈরি হয়েছে");
    await load();
  };

  const resolve = async (c: CaseItem) => {
    await api(`/api/v1/cases/${c.id}`, { method: "PATCH", body: JSON.stringify({
      title: c.title, profile_id: profileId, document_ids: c.document_ids,
      subjects: c.subjects, priority: c.priority, assignee: c.assignee,
      due_date: c.due_date, status: "in_progress", notes: c.notes,
      checklist: c.checklist.map((i: any) => (
        i.evidence_document_id || i.evidence_field
          ? { ...i, state: "reviewed", done: true } : i)),
    }) });
    await load();
  };

  const packPdf = async (c: CaseItem) => {
    const items = c.document_ids.map((id) => (
      { document_id: id, profile_id: profileId }));
    const done: any = await api(`/api/v1/cases/${c.id}/package`,
      { method: "POST", body: JSON.stringify(
        { items, format: "pdf", confirmed: true }) });
    setStatus(`PDF package saved encrypted: ${done.document_id}`);
  };

  const pack = async (c: CaseItem) => {
    const items = c.document_ids.map((id) => (
      { document_id: id, profile_id: profileId }));
    const preview: any = await api(`/api/v1/cases/${c.id}/package`,
      { method: "POST", body: JSON.stringify({ items, format: "zip" }) });
    const done: any = await api(`/api/v1/cases/${c.id}/package`,
      { method: "POST", body: JSON.stringify(
        { items, format: "zip", confirmed: true }) });
    setStatus(`Package preview ${preview.manifest.length} file(s); ` +
      `saved encrypted package ${done.document_id}`);
  };

  return (
    <main className="card">
      <h2>Cases / কেসসমূহ</h2>
      {status && <p className="ok">{status}</p>}
      <label>Title<input value={title}
        onChange={(e) => setTitle(e.target.value)} /></label>
      <label>Profile / প্রোফাইল
        <select value={profileId} onChange={(e) => setProfileId(e.target.value)}>
          <option value="">—</option>
          {profiles.map((p) => <option key={p.id} value={p.id}>
            {p.display_name}</option>)}
        </select></label>
      <label>Document / নথি
        <select value={docId} onChange={(e) => setDocId(e.target.value)}>
          <option value="">—</option>
          {docs.map((d) => <option key={d.id} value={d.id}>{d.title}</option>)}
        </select></label>
      <button onClick={create}>Create case</button>
      <Templates profileId={profileId} setStatus={setStatus} />
      <Admin setStatus={setStatus} />
      {cases.map((c) => (
        <section key={c.id}>
          <h3>{c.title} — {c.status} · {c.priority} · {c.progress_percent}%</h3>
          <p>Assignee: {c.assignee} · Due: {c.due_date}</p>
          {c.checklist.map((i) => <p key={i.item}>{i.item}: {i.state}</p>)}
          {c.notes.map((n, i) => <p key={i}>Note: {n.text}</p>)}
          <p>Activity: {c.activity.map((a) => a.event).join(", ")}</p>
          <button onClick={() => resolve(c)}>Resolve missing items</button>
          <button onClick={() => pack(c)}>Preview &amp; export ZIP package</button>
          <button onClick={() => packPdf(c)}>Export PDF package</button>
        </section>
      ))}
    </main>
  );
}

function Templates({ profileId, setStatus }:
  { profileId: string; setStatus: (s: string) => void }) {
  const generate = async () => {
    const template: any = await api("/api/v1/templates", {
      method: "POST", body: JSON.stringify({
        name: "Service letter",
        body_en: "Dear {{full_name}}, your document {{document_number}} is ready.",
        body_bn: "প্রিয় {{full_name}}, আপনার নথি প্রস্তুত।" }) });
    const preview: any = await api(`/api/v1/templates/${template.id}/render`,
      { method: "POST", body: JSON.stringify({ profile_id: profileId }) });
    const done: any = await api(`/api/v1/templates/${template.id}/render`,
      { method: "POST", body: JSON.stringify(
        { profile_id: profileId, confirmed: true }) });
    setStatus(`Template preview: ${preview.text} | generated ${done.document_id}`);
  };
  const batch = async () => {
    const recipe: any = await api("/api/v1/templates/recipes", {
      method: "POST", body: JSON.stringify(
        { name: "OCR batch", steps: [{ operation: "ocr" }] }) });
    setStatus(`Recipe ${recipe.name} v${recipe.version} ready for batch selection`);
  };
  return (<section><h3>Templates &amp; batch / টেমপ্লেট ও ব্যাচ</h3>
    <button onClick={generate}>Generate document from template</button>
    <button onClick={batch}>Create OCR recipe</button>
    <BatchSelect setStatus={setStatus} /></section>);
}

function BatchSelect({ setStatus }: { setStatus: (s: string) => void }) {
  const [docs, setDocs] = useState<{ id: string; title: string }[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  useEffect(() => { api("/api/v1/documents").then((r: any) =>
    setDocs(r.documents || [])); }, []);
  const run = async () => {
    const recipe: any = await api("/api/v1/templates/recipes", {
      method: "POST", body: JSON.stringify(
        { name: "Compress batch", steps: [{ operation: "pdf_compress" }] }) });
    const batch: any = await api("/api/v1/templates/batch", {
      method: "POST", body: JSON.stringify(
        { recipe_id: recipe.id, document_ids: selected }) });
    setStatus(`Batch started: ${batch.job_ids.length} job(s)`);
  };
  return (<div><h4>Batch multi-select / ব্যাচ নির্বাচন</h4>
    {docs.map((d) => <label key={d.id}>
      <input type="checkbox" checked={selected.includes(d.id)}
        onChange={(e) => setSelected(e.target.checked
          ? [...selected, d.id] : selected.filter((x) => x !== d.id))} />
      {d.title}</label>)}
    <button onClick={run} disabled={!selected.length}>Run batch</button></div>);
}

function Admin({ setStatus }: { setStatus: (s: string) => void }) {
  const [users, setUsers] = useState<any[]>([]);
  const [settings, setSettings] = useState<any>(null);
  useEffect(() => {
    api("/api/v1/admin/users").then((r: any) => setUsers(r.users));
    api("/api/v1/admin/settings").then((r: any) => setSettings(r.settings));
  }, []);
  const createUser = async () => {
    const user: any = await api("/api/v1/admin/users", { method: "POST",
      body: JSON.stringify({ username: "operator1",
        display_name: "Synthetic Operator",
        password: "synthetic-operator-password", role: "operator" }) });
    setStatus(`User created: ${user.username} (${user.role})`);
  };
  const share = async () => {
    const docs: any = await api("/api/v1/documents");
    if (!docs.documents?.length) return;
    const preview: any = await api("/api/v1/admin/shares", { method: "POST",
      body: JSON.stringify({ document_id: docs.documents[0].id }) });
    const done: any = await api("/api/v1/admin/shares", { method: "POST",
      body: JSON.stringify({ document_id: docs.documents[0].id,
        confirmed: true }) });
    setStatus(`Share preview ${preview.scope}; token issued ${done.share_id}`);
  };
  const collect = async () => {
    const row: any = await api("/api/v1/admin/collections", { method: "POST",
      body: JSON.stringify({ title: "Synthetic document request" }) });
    setStatus(`Collection request created: ${row.id} (upload-only)`);
  };
  return (<section><h3>Administration &amp; sharing / প্রশাসন ও শেয়ারিং</h3>
    {users.map((u) => <p key={u.id}>{u.username} — {u.role} — {u.status}
      · sessions {u.active_sessions}</p>)}
    {settings && <p>Language: {settings.language} · Retention:
      {settings.retention_days} days · OCR: {settings.ocr_language}</p>}
    <button onClick={createUser}>Create operator account</button>
    <button onClick={share}>Preview &amp; create share link</button>
    <button onClick={collect}>Create collection request</button>
  </section>);
}
