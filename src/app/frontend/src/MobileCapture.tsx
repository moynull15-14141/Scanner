import { useState } from "react";
import { api } from "./api";

// Responsive mobile capture + desktop pairing (PH-11.04).
export default function MobileCapture() {
  const [status, setStatus] = useState("");
  const [token, setToken] = useState("");
  const [error, setError] = useState("");
  const [pairingId, setPairingId] = useState("");
  const [approved, setApproved] = useState(false);
  // pair() used to call the confirm endpoint itself, one line after telling
  // the operator to confirm on the desktop. The backend refuses an
  // unconfirmed pairing, but code that confirms on the human's behalf makes
  // that gate decorative: nobody ever approved the transfer. Approval is now
  // an explicit action somebody has to take.
  const pair = async () => {
    const row: any = await api("/api/v1/mobile/pairings", { method: "POST" });
    setToken(row.token);
    setPairingId(row.id);
    setApproved(false);
    setError("");
    setStatus(`Pairing QR payload: ${row.qr_payload}`
      + " - approve it on the desktop before capturing.");
  };
  const approve = async () => {
    await api(`/api/v1/mobile/pairings/${pairingId}/confirm`,
      { method: "POST" });
    setApproved(true);
    setStatus("Pairing approved. Captures will reach the review queue.");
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
        const why = code === "mobile.not_confirmed"
          ? "this pairing has not been approved on the desktop yet"
          : code;
        setError(`${file.name} was not accepted: ${why}`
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
    {pairingId && !approved &&
      <button onClick={approve}>Approve this pairing on the desktop</button>}
    <label>Camera / gallery
      <input type="file" accept="image/*" capture="environment" multiple
        onChange={(e) => e.target.files?.length
          && upload(e.target.files)} />
    </label>
    <p>Pages go to the desktop review queue. Nothing is auto-verified.</p>
    <p>Approval and capture are separate steps. In this single-page build
      both are shown together; the approving operator and the capturing
      phone are the same browser, so the separation is procedural here and
      is enforced per pairing by the backend, not by the device.</p>
  </main>);
}
