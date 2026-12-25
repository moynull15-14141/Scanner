import { useState } from "react";
import { api } from "./api";

// Responsive mobile capture + desktop pairing (PH-11.04).
export default function MobileCapture() {
  const [status, setStatus] = useState("");
  const [token, setToken] = useState("");
  const pair = async () => {
    const row: any = await api("/api/v1/mobile/pairings", { method: "POST" });
    setToken(row.token);
    setStatus(`Pairing QR payload: ${row.qr_payload} (confirm on desktop)`);
    await api(`/api/v1/mobile/pairings/${row.id}/confirm`, { method: "POST" });
  };
  const upload = async (file: File) => {
    const response = await fetch(
      `/api/v1/mobile/upload/${token}?filename=${file.name}`,
      { method: "POST", body: file });
    const result = await response.json();
    setStatus(`Uploaded to review queue: ${result.document_id}`);
  };
  return (<main className="card"><h2>Mobile capture / মোবাইল ক্যাপচার</h2>
    {status && <p className="ok">{status}</p>}
    <button onClick={pair}>Create QR pairing</button>
    <label>Camera / gallery
      <input type="file" accept="image/*" capture="environment" multiple
        onChange={(e) => e.target.files && upload(e.target.files[0])} />
    </label>
    <p>Pages go to the desktop review queue. Nothing is auto-verified.</p>
  </main>);
}
