import { useCallback, useEffect, useRef, useState } from "react";
import { api, getCsrf } from "./api";

/**
 * Device workspace: scanners and mobile capture (REC-07 section 8).
 *
 * This file used to be the phone's own capture page, bundled into the
 * desktop application and shown to whoever opened the Mobile tab. That had
 * two problems. The operator approving a pairing and the phone being
 * approved were the same browser, so the separation section 6.3 asks for
 * was procedural at best; and the page uploaded through the main backend,
 * which is the surface section 6.1 says must not be the one exposed to the
 * office network.
 *
 * The phone's page now lives on the capture service and is served to the
 * phone. What is left here is the operator's side: turn capture on, show a
 * code, approve or refuse the device that asks, review what arrives --
 * and the scanner controls, which had never been built at all (F-UX-003).
 */

type AdapterState = {
  adapter: string; available: boolean; detail: string; devices: number;
  status?: string; error_code?: string;
};
type Device = {
  device_id: string; name: string; adapter: string; hardware: boolean;
  connection: string; status: string; detail: string;
};
type Capabilities = {
  resolutions_dpi: number[]; color_modes: string[]; paper_sizes: string[];
  sources: string[]; duplex: boolean; max_pages: number | null;
  measured: boolean; notes: string[];
};
type JobView = {
  id: string; status: string; progress: number; error_code: string | null;
  result?: {
    document_ids?: string[];
    pages?: { page_no: number; document_id: string; mime_type: string }[];
    acquisition?: {
      device_name?: string; hardware?: boolean; requested?: Record<string, unknown>;
      applied?: Record<string, unknown>; partial_reason?: string | null;
      cancelled?: boolean; pages_acquired?: number; pages_requested?: number;
    };
  };
};
type LanState = {
  enabled: boolean; status: string; detail?: string; host?: string;
  port?: number; loopback_only?: boolean; base_url?: string;
  seconds_remaining?: number;
  tls?: { ca_fingerprint_sha256: string; not_after: string; san_kind: string;
          key_protection: string };
  addresses: { address: string; reachable_from_other_devices: boolean;
               note: string }[];
};
type Pairing = {
  id: string; status: string; device_label: string;
  requested_at: string | null; approved_at: string | null;
  capture_expires_at: string | null; last_seen_at: string | null;
  awaiting_approval: boolean; received_documents: number;
};
type BatchPage = {
  page_no: number; document_id: string; received_at: string | null;
  retaken: boolean; replaced_count: number;
};
type Batch = {
  batch_id: string; status: string; declared_pages: number;
  received_pages: number; short_transfer: boolean;
  created_at: string | null; completed_at: string | null;
  provenance: { pairing_id: string; device_label: string;
                approved_at: string | null; pairing_status: string };
  pages: BatchPage[]; verified: boolean;
};

/** The vocabulary section 8 asks the diagnostics panel to speak. */
const STATE_WORDS: Record<string, string> = {
  connected: "Connected",
  available: "Available",
  busy: "Busy",
  offline: "Offline",
  unsupported: "Unsupported",
  not_configured: "Not configured",
  permission_required: "Permission required",
  environment_blocked: "Blocked by this environment",
  hardware_unverified: "Hardware unverified",
};

function stateClass(status: string): string {
  if (status === "connected" || status === "available") return "ok";
  if (status === "unsupported" || status === "offline") return "error";
  return "warning";
}

function Measured({ status }: { status: string }) {
  return (
    <span className={`badge ${stateClass(status)}`}>
      {STATE_WORDS[status] ?? status}
    </span>
  );
}

export default function DeviceWorkspace() {
  return (
    <div className="split wide">
      <ScannerSection />
      <MobileSection />
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Scanners                                                            */
/* ------------------------------------------------------------------ */

function ScannerSection() {
  const [adapters, setAdapters] = useState<AdapterState[]>([]);
  const [devices, setDevices] = useState<Device[]>([]);
  const [twain, setTwain] = useState("");
  const [selected, setSelected] = useState("");
  const [caps, setCaps] = useState<Capabilities | null>(null);
  const [settings, setSettings] = useState({
    dpi: 300, color_mode: "color", paper_size: "A4",
    source: "flatbed", duplex: false, pages: 1,
  });
  const [job, setJob] = useState<JobView | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const stream = useRef<EventSource | null>(null);

  const refresh = useCallback(async () => {
    setError("");
    try {
      const body = await api<{ devices: Device[]; adapters: AdapterState[];
                               twain: string }>("/api/v1/scanner/devices");
      setAdapters(body.adapters);
      setDevices(body.devices);
      setTwain(body.twain);
      if (!body.devices.some((d) => d.device_id === selected)) {
        setSelected(body.devices[0]?.device_id ?? "");
      }
    } catch (e) { setError(String((e as Error).message)); }
  }, [selected]);

  useEffect(() => { void refresh(); }, []); // eslint-disable-line

  useEffect(() => {
    if (!selected) { setCaps(null); return; }
    let cancelled = false;
    (async () => {
      try {
        const body = await api<{ capabilities: Capabilities }>(
          `/api/v1/scanner/capabilities?device_id=${encodeURIComponent(selected)}`);
        if (cancelled) return;
        setCaps(body.capabilities);
        // Snap the form to what this device actually offers, rather than
        // leaving a value selected that the device will refuse.
        setSettings((current) => ({
          ...current,
          dpi: body.capabilities.resolutions_dpi.includes(current.dpi)
            ? current.dpi : (body.capabilities.resolutions_dpi[0] ?? 300),
          color_mode: body.capabilities.color_modes.includes(current.color_mode)
            ? current.color_mode : (body.capabilities.color_modes[0] ?? "color"),
          paper_size: body.capabilities.paper_sizes.includes(current.paper_size)
            ? current.paper_size : (body.capabilities.paper_sizes[0] ?? "A4"),
          source: body.capabilities.sources.includes(current.source)
            ? current.source : (body.capabilities.sources[0] ?? "flatbed"),
          duplex: current.duplex && body.capabilities.duplex,
        }));
      } catch (e) { if (!cancelled) setError(String((e as Error).message)); }
    })();
    return () => { cancelled = true; };
  }, [selected]);

  useEffect(() => () => stream.current?.close(), []);

  const watch = useCallback((jobId: string) => {
    stream.current?.close();
    const source = new EventSource(`/api/v1/jobs/${jobId}/events`);
    stream.current = source;
    const settle = async () => {
      const body = await api<JobView>(`/api/v1/jobs/${jobId}`);
      setJob(body);
      if (["succeeded", "failed", "cancelled"].includes(body.status)) {
        source.close();
        setBusy(false);
      }
    };
    source.onmessage = () => { void settle(); };
    source.addEventListener("progress", () => { void settle(); });
    source.onerror = () => { source.close(); void settle(); };
  }, []);

  async function acquire() {
    setError(""); setJob(null); setBusy(true);
    try {
      const body = await api<{ job_id: string }>(
        "/api/v1/scanner/acquisitions",
        { method: "POST", body: JSON.stringify({ device_id: selected, ...settings }) });
      watch(body.job_id);
    } catch (e) {
      setBusy(false);
      setError(String((e as Error).message));
    }
  }

  async function cancel() {
    if (!job) return;
    try {
      await api(`/api/v1/jobs/${job.id}/cancel`, { method: "POST" });
    } catch (e) { setError(String((e as Error).message)); }
  }

  const device = devices.find((d) => d.device_id === selected);
  const acq = job?.result?.acquisition;

  return (
    <section className="card">
      <h2>Scanner / স্ক্যানার</h2>
      {error && <p className="error">{error}</p>}

      <div className="controls">
        <button onClick={() => void refresh()}>Refresh devices</button>
      </div>

      <div className="stats">
        {adapters.map((a) => (
          <div className="stat" key={a.adapter}>
            <strong>{a.adapter}</strong>{" "}
            <Measured status={a.status ?? (a.available ? "available" : "unsupported")} />
            <div className="badge">{a.devices} device{a.devices === 1 ? "" : "s"}</div>
            {a.detail && <p className="tagline">{a.detail}</p>}
          </div>
        ))}
      </div>

      <label>Device
        <select value={selected} onChange={(e) => setSelected(e.target.value)}>
          {devices.length === 0 && <option value="">No scanner found</option>}
          {devices.map((d) => (
            <option key={d.device_id} value={d.device_id}>
              {d.name}{d.hardware ? "" : " — not real hardware"}
            </option>
          ))}
        </select>
      </label>

      {device && (
        <p className={device.hardware ? "ok" : "warning"}>
          <Measured status={device.status} />{" "}
          {device.hardware
            ? `Connected over ${device.connection}.`
            : "This is SCANER's built-in test device. It generates pages; "
              + "it does not scan anything."}
          {device.detail && ` ${device.detail}`}
        </p>
      )}

      {caps && (
        <>
          <p className={caps.measured ? "ok" : "warning"}>
            {caps.measured
              ? "Capabilities below were read from the device."
              : "Capabilities below are declared by SCANER, not measured "
                + "from hardware."}
          </p>
          {caps.notes.map((note) => (
            <p className="warning" key={note}>{note}</p>
          ))}

          <div className="controls">
            <label>Resolution
              <select value={settings.dpi}
                onChange={(e) => setSettings({ ...settings, dpi: Number(e.target.value) })}>
                {caps.resolutions_dpi.map((dpi) => (
                  <option key={dpi} value={dpi}>{dpi} dpi</option>))}
              </select>
            </label>
            <label>Colour
              <select value={settings.color_mode}
                onChange={(e) => setSettings({ ...settings, color_mode: e.target.value })}>
                {caps.color_modes.map((mode) => (
                  <option key={mode} value={mode}>{mode}</option>))}
              </select>
            </label>
            <label>Paper
              <select value={settings.paper_size}
                onChange={(e) => setSettings({ ...settings, paper_size: e.target.value })}>
                {caps.paper_sizes.map((size) => (
                  <option key={size} value={size}>{size}</option>))}
              </select>
            </label>
            <label>Source
              <select value={settings.source}
                onChange={(e) => setSettings({
                  ...settings, source: e.target.value,
                  duplex: e.target.value === "adf" && settings.duplex,
                  pages: e.target.value === "adf" ? settings.pages : 1 })}>
                {caps.sources.map((source) => (
                  <option key={source} value={source}>
                    {source === "adf" ? "Document feeder" : "Flatbed"}
                  </option>))}
              </select>
            </label>
            <label>Pages
              <input type="number" min={1}
                max={caps.max_pages ?? 30}
                disabled={settings.source !== "adf"}
                value={settings.pages}
                onChange={(e) => setSettings({ ...settings, pages: Number(e.target.value) })} />
            </label>
            <label className="inline">
              <input type="checkbox" checked={settings.duplex}
                disabled={!caps.duplex || settings.source !== "adf"}
                onChange={(e) => setSettings({ ...settings, duplex: e.target.checked })} />
              Both sides{!caps.duplex && " (this device does not report duplex)"}
            </label>
          </div>
          {settings.source !== "adf" && (
            <p className="tagline">
              Multiple pages and duplex need the document feeder.
            </p>
          )}
        </>
      )}

      <div className="controls">
        <button className="primary" disabled={!selected || busy}
          onClick={() => void acquire()}>
          {busy ? "Scanning…" : "Start scan"}
        </button>
        <button disabled={!job || !["queued", "running"].includes(job.status)}
          onClick={() => void cancel()}>Cancel</button>
      </div>

      {job && (
        <div className="card">
          <p>
            Acquisition <span className="badge">{job.status}</span>{" "}
            {job.error_code && <span className="badge error">{job.error_code}</span>}
          </p>
          <progress max={100} value={job.progress} />
          {acq && (
            <>
              <p className="tagline">
                {acq.pages_acquired ?? 0} of {acq.pages_requested ?? 0} page(s)
                from {acq.device_name}
                {acq.hardware === false && " (test device)"}.
              </p>
              {acq.partial_reason && (
                <p className="warning">
                  Stopped early: {acq.partial_reason}. The pages already
                  scanned were kept.
                </p>
              )}
              {acq.applied && (
                <details>
                  <summary>What the scanner actually applied</summary>
                  <div className="split">
                    <div>
                      <strong>Requested</strong>
                      <pre>{JSON.stringify(acq.requested, null, 1)}</pre>
                    </div>
                    <div>
                      <strong>Applied</strong>
                      <pre>{JSON.stringify(acq.applied, null, 1)}</pre>
                    </div>
                  </div>
                </details>
              )}
            </>
          )}
          {job.result?.pages?.length ? (
            <>
              <div className="thumb-grid">
                {job.result.pages.map((page) => (
                  <figure className="thumb" key={page.document_id}>
                    <img alt={`Page ${page.page_no}`}
                      src={`/api/v1/documents/${page.document_id}/preview`} />
                    <figcaption>
                      Page {page.page_no} · {page.mime_type}
                    </figcaption>
                  </figure>
                ))}
              </div>
              <p className="warning">
                Scanned pages are in the document list, unverified, until
                somebody reviews them.
              </p>
            </>
          ) : null}
        </div>
      )}

      <p className="tagline">TWAIN: {twain}</p>
    </section>
  );
}

/* ------------------------------------------------------------------ */
/* Mobile capture                                                      */
/* ------------------------------------------------------------------ */

function MobileSection() {
  const [state, setState] = useState<LanState | null>(null);
  const [host, setHost] = useState("127.0.0.1");
  const [minutes, setMinutes] = useState(20);
  const [pairings, setPairings] = useState<Pairing[]>([]);
  const [batches, setBatches] = useState<Batch[]>([]);
  const [code, setCode] = useState<{ id: string; image: string;
                                     expires_in_minutes: number } | null>(null);
  const [error, setError] = useState("");
  const [left, setLeft] = useState(0);

  const load = useCallback(async () => {
    try {
      const [lan, paired, queue] = await Promise.all([
        api<LanState>("/api/v1/mobile/lan"),
        api<{ pairings: Pairing[] }>("/api/v1/mobile/pairings"),
        api<{ batches: Batch[] }>("/api/v1/mobile/incoming"),
      ]);
      setState(lan);
      setLeft(lan.seconds_remaining ?? 0);
      setPairings(paired.pairings);
      setBatches(queue.batches);
    } catch (e) { setError(String((e as Error).message)); }
  }, []);

  useEffect(() => { void load(); }, [load]);

  // Poll while capture is on: a device asking to pair is something the
  // operator has to notice, and they are looking at this panel.
  useEffect(() => {
    if (!state?.enabled) return;
    const timer = window.setInterval(() => { void load(); }, 3000);
    return () => window.clearInterval(timer);
  }, [state?.enabled, load]);

  useEffect(() => {
    if (!state?.enabled) return;
    const timer = window.setInterval(
      () => setLeft((s) => (s > 0 ? s - 1 : 0)), 1000);
    return () => window.clearInterval(timer);
  }, [state?.enabled]);

  async function enable() {
    setError("");
    try {
      setState(await api<LanState>("/api/v1/mobile/lan/enable", {
        method: "POST",
        body: JSON.stringify({ host, port: 8443, minutes }) }));
      await load();
    } catch (e) { setError(String((e as Error).message)); }
  }

  async function disable() {
    setError("");
    if (code) URL.revokeObjectURL(code.image);
    setCode(null);
    try {
      await api("/api/v1/mobile/lan/disable", { method: "POST" });
      await load();
    } catch (e) { setError(String((e as Error).message)); }
  }

  async function makeCode() {
    setError("");
    try {
      const body = await api<{ id: string; qr_endpoint: string; code: string;
                               expires_in_minutes: number }>(
        "/api/v1/mobile/pairings", { method: "POST" });
      // Fetched as a blob so the pairing code stays in a request body.
      // As a query parameter it would be in the browser's network log and
      // in anything that records URLs.
      const response = await fetch(body.qr_endpoint, {
        method: "POST", credentials: "same-origin",
        headers: { "content-type": "application/json",
                   "x-csrf-token": getCsrf() },
        body: JSON.stringify({ code: body.code }) });
      if (!response.ok) throw new Error("The pairing code could not be drawn");
      if (code) URL.revokeObjectURL(code.image);
      setCode({ id: body.id,
                image: URL.createObjectURL(await response.blob()),
                expires_in_minutes: body.expires_in_minutes });
      await load();
    } catch (e) { setError(String((e as Error).message)); }
  }

  async function decide(id: string, action: "approve" | "reject" | "revoke") {
    setError("");
    try {
      await api(`/api/v1/mobile/pairings/${id}/${action}`, { method: "POST" });
      await load();
    } catch (e) { setError(String((e as Error).message)); }
  }

  async function review(batch: string, action: "accept" | "reject") {
    setError("");
    try {
      await api(`/api/v1/mobile/incoming/${batch}/${action}`, {
        method: "POST", body: JSON.stringify({ note: "" }) });
      await load();
    } catch (e) { setError(String((e as Error).message)); }
  }

  const waiting = pairings.filter((p) => p.awaiting_approval);
  const active = pairings.filter((p) => p.status === "approved");

  return (
    <section className="card">
      <h2>Mobile capture / মোবাইল ক্যাপচার</h2>
      {error && <p className="error">{error}</p>}

      <div className="stat">
        <Measured status={state?.status ?? "not_configured"} />
        {state?.enabled ? (
          <>
            <p className="ok">
              Listening on {state.base_url} — closes in{" "}
              {Math.floor(left / 60)}m {left % 60}s.
            </p>
            {state.loopback_only && (
              <p className="warning">
                This address is reachable only from this computer, so a
                phone cannot reach it. Choose a network address to pair a
                real device.
              </p>
            )}
            <p className="tagline">
              TLS key: {state.tls?.key_protection} · certificate valid to{" "}
              {state.tls?.not_after?.slice(0, 10)}
            </p>
          </>
        ) : (
          <p>{state?.detail ?? "Mobile capture is off."}</p>
        )}
      </div>

      {!state?.enabled ? (
        <div className="controls">
          <label>Address
            <select value={host} onChange={(e) => setHost(e.target.value)}>
              {(state?.addresses ?? []).map((a) => (
                <option key={a.address} value={a.address}>
                  {a.address}{a.reachable_from_other_devices
                    ? "" : " (this computer only)"}
                </option>))}
            </select>
          </label>
          <label>Stay on for
            <select value={minutes}
              onChange={(e) => setMinutes(Number(e.target.value))}>
              {[5, 10, 20, 40, 60].map((m) => (
                <option key={m} value={m}>{m} minutes</option>))}
            </select>
          </label>
          <button className="primary" onClick={() => void enable()}>
            Turn on mobile capture
          </button>
        </div>
      ) : (
        <div className="controls">
          <button onClick={() => void makeCode()}>Create pairing code</button>
          <button onClick={() => void disable()}>
            Turn off mobile capture
          </button>
          <a className="button-link" href="/api/v1/mobile/ca-certificate"
            download>
            Download the certificate for the phone
          </a>
        </div>
      )}

      {state?.enabled && (
        <p className="tagline">
          Install the certificate on the phone once, before the first
          pairing. SCANER will not ask anyone to dismiss a security warning.
        </p>
      )}

      {code && (
        <div className="card">
          <p>Scan this on the phone. It expires in{" "}
            {code.expires_in_minutes} minutes.</p>
          <img alt="Pairing code" className="preview" src={code.image} />
          <p className="tagline">
            The phone will ask to pair. Nothing transfers until you approve
            it below.
          </p>
        </div>
      )}

      <h3>Devices asking to pair</h3>
      {waiting.length === 0 && <p className="tagline">Nothing waiting.</p>}
      {waiting.map((p) => (
        <div className="stat" key={p.id}>
          <strong>{p.device_label || "Unrecognised device"}</strong>
          <p className="tagline">Asked at {p.requested_at?.slice(11, 19)}</p>
          <div className="controls">
            <button className="primary"
              onClick={() => void decide(p.id, "approve")}>Approve</button>
            <button onClick={() => void decide(p.id, "reject")}>Refuse</button>
          </div>
        </div>
      ))}

      <h3>Paired devices</h3>
      {active.length === 0 && <p className="tagline">None.</p>}
      {active.map((p) => (
        <div className="stat" key={p.id}>
          <strong>{p.device_label}</strong>{" "}
          <span className="badge">{p.received_documents} page(s) received</span>
          <p className="tagline">
            Approved {p.approved_at?.slice(11, 19)} · permission ends{" "}
            {p.capture_expires_at?.slice(11, 19)}
            {p.last_seen_at && ` · last seen ${p.last_seen_at.slice(11, 19)}`}
          </p>
          <button onClick={() => void decide(p.id, "revoke")}>
            Revoke access
          </button>
        </div>
      ))}

      <h3>Incoming transfers</h3>
      {batches.length === 0 && <p className="tagline">Nothing to review.</p>}
      {batches.map((b) => (
        <div className="card" key={b.batch_id}>
          <p>
            <strong>{b.received_pages} page(s)</strong> from{" "}
            {b.provenance.device_label || "an unrecognised device"}{" "}
            <span className="badge">{b.status}</span>
            {b.short_transfer && (
              <span className="badge warning">
                {b.declared_pages} were expected
              </span>)}
          </p>
          <p className="tagline">
            Captured {b.created_at?.replace("T", " ").slice(0, 19)}
            {b.completed_at && ` · sent ${b.completed_at.slice(11, 19)}`}
          </p>
          <div className="thumb-grid">
            {b.pages.map((page) => (
              <figure className="thumb" key={page.document_id}>
                <img alt={`Page ${page.page_no}`}
                  src={`/api/v1/documents/${page.document_id}/preview`} />
                <figcaption>
                  Page {page.page_no}{page.retaken && " · retaken"}
                </figcaption>
              </figure>))}
          </div>
          {b.status === "complete" && (
            <div className="controls">
              <button className="primary"
                onClick={() => void review(b.batch_id, "accept")}>
                Accept into documents
              </button>
              <button onClick={() => void review(b.batch_id, "reject")}>
                Reject
              </button>
            </div>)}
          <p className="warning">
            Accepting puts these pages in the document list. It does not
            verify them, and does not attach them to anybody.
          </p>
        </div>
      ))}
    </section>
  );
}
