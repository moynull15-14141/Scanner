import { useState } from "react";
import { api } from "./api";

// Responsive mobile capture + desktop pairing (PH-11.04).
export default function MobileCapture() {
  const [status, setStatus] = useState("");
  const [token, setToken] = useState("");
  const [error, setError] = useState("");
  const pair = async () => {
    const row: any = await api("/api/v1/mobile/pairings", { method: "POST" });
    setToken(row.token);
    setStatus(`Pairing QR payload: ${row.qr_payload} (confirm on desktop)`);
    await api(`/api/v1/mobile/pairings/${row.id}/confirm`, { method: "POST" });
  };
  // The route is /api/v1/mobile/upload and the pairing token travels in the
  // x-scaner-pairing header. This posted to /upload/<token> with no header,
  // so every mobile capture answered 404 and the page then reported
  // "Uploaded to review queue: undefined" because it never checked.
  const upload = async (files: FileList) => {
    const sent: string[] = [];
    for (const file of Array.from(files)) {
      const response = await fetch(
        `/api/v1/mobile/upload?filename=${encodeURIComponent(file.name)}`,
        { method: "POST", body: file,
          headers: { "x-scaner-pairing": token } });
      if (!response.ok) {
        let code = `HTTP ${response.status}`;
        try { code = (await response.json()).code || code; } catch { /* */ }
        setError(`${file.name} was not accepted: ${code}`
          + (sent.length ? ` (${sent.length} already sent)` : ""));
        return;
      }
      sent.push((await response.json()).document_id);
    }
    setError("");
    // Every selected page is sent, not only the first: the input accepts
    // multiple files and dropping the rest silently is data loss.
    setStatus(`${sent.length} page(s) sent to the desktop review queue.`);
  };
  return (<main className="card"><h2>Mobile capture / মোবাইল ক্যাপচার</h2>
    {error && <p className="error">{error}</p>}
    {status && <p className="ok">{status}</p>}
    <button onClick={pair}>Create QR pairing</button>
    <label>Camera / gallery
      <input type="file" accept="image/*" capture="environment" multiple
        onChange={(e) => e.target.files?.length
          && upload(e.target.files)} />
    </label>
    <p>Pages go to the desktop review queue. Nothing is auto-verified.</p>
  </main>);
}
