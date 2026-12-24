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
      checklist: c.checklist.map((i) => ({ ...i, state: "reviewed", done: true })),
    }) });
    await load();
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
      {cases.map((c) => (
        <section key={c.id}>
          <h3>{c.title} — {c.status} · {c.priority} · {c.progress_percent}%</h3>
          <p>Assignee: {c.assignee} · Due: {c.due_date}</p>
          {c.checklist.map((i) => <p key={i.item}>{i.item}: {i.state}</p>)}
          {c.notes.map((n, i) => <p key={i}>Note: {n.text}</p>)}
          <p>Activity: {c.activity.map((a) => a.event).join(", ")}</p>
          <button onClick={() => resolve(c)}>Resolve missing items</button>
          <button onClick={() => pack(c)}>Preview &amp; export package</button>
        </section>
      ))}
    </main>
  );
}
