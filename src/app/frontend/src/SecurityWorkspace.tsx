import { useEffect, useState } from "react";
import { api } from "./api";
import type { Strings } from "./i18n";

/**
 * REC-08 Phase M -- the second factor, reachable.
 *
 * The audit of section 17 found MFA fully implemented on the server since
 * REC-03 -- TOTP per RFC 6238, encrypted secret, single-use recovery codes,
 * replay refusal, throttling, an audited administrator reset, and a session
 * gate in require_permission() -- and completely absent from the interface.
 * `grep -rn mfa src/app/frontend/src` returned nothing. An ordinary office
 * employee therefore had no way to turn it on, and a user who somehow had it
 * enrolled could sign in to an application in which every action failed
 * (F-MFA-001).
 *
 * This panel is per-account, not administrative: every role reaches it,
 * because the factor belongs to the person and not to the workspace. Turning
 * it off is the administrator reset endpoint and is shown only to an
 * administrator, which is the permission the server itself requires.
 *
 * What this panel does NOT do is make MFA mandatory. No workspace or role
 * policy in SCANER can require a second factor; enrolment is opt-in per user.
 * That gap is recorded honestly below and in the readiness gates, rather
 * than being hidden behind a control that suggests otherwise.
 */

interface Status {
  enabled: boolean;
  state: string;
  method: string | null;
  recovery_codes_remaining?: number;
  locked_out?: boolean;
  confirmed_at?: string | null;
  session_satisfied?: boolean;
}

interface Enrolment {
  secret: string;
  provisioning_uri: string;
  digits: number;
  period_seconds: number;
}

interface Props { t: Strings; role: string; userId: string }

export default function SecurityWorkspace({ t, role, userId }: Props) {
  const [status, setStatus] = useState<Status | null>(null);
  const [enrolment, setEnrolment] = useState<Enrolment | null>(null);
  const [recovery, setRecovery] = useState<string[] | null>(null);
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  const load = async () => {
    try {
      setStatus(await api<Status>("/api/v1/auth/mfa/status"));
      setError("");
    } catch (e) { setError(String((e as Error).message)); }
  };
  useEffect(() => { void load(); }, []);

  const begin = async () => {
    setBusy(true); setError(""); setNotice(""); setRecovery(null);
    try {
      setEnrolment(await api<Enrolment>("/api/v1/auth/mfa/enroll",
        { method: "POST" }));
      await load();
    } catch (e) { setError(String((e as Error).message)); }
    finally { setBusy(false); }
  };

  const confirm = async () => {
    setBusy(true); setError(""); setNotice("");
    try {
      const r = await api<{ recovery_codes: string[] }>(
        "/api/v1/auth/mfa/confirm",
        { method: "POST", body: JSON.stringify({ code: code.trim() }) });
      setRecovery(r.recovery_codes);
      /* The setup key is not kept on screen once the factor is active: it
         is shown once, as the server's own note says. */
      setEnrolment(null); setCode("");
      /* No banner saying it is on: the status line below says that, and
         saying it twice on one screen reads as two different facts. */
      await load();
    } catch (e) { setError(String((e as Error).message)); }
    finally { setBusy(false); }
  };

  const turnOff = async () => {
    setBusy(true); setError(""); setNotice("");
    try {
      await api("/api/v1/auth/mfa/reset", { method: "POST",
        body: JSON.stringify({ user_id: userId }) });
      setEnrolment(null); setRecovery(null); setCode("");
      setNotice(t.twoStepOff);
      await load();
    } catch (e) { setError(String((e as Error).message)); }
    finally { setBusy(false); }
  };

  if (!status && !error) return <p className="muted">{t.loading}</p>;

  const state = status?.state ?? "not_enrolled";

  return (
    <div className="stack">
      <div className="page-head"><h2>{t.signInSecurity}</h2></div>

      {error && <p className="error" role="alert">{error}</p>}
      {notice && <p className="ok" role="status">{notice}</p>}

      <section className="panel">
        <h3>{t.twoStepTitle}</h3>
        <p className="tagline">{t.twoStepWhat}</p>

        <p role="status" data-mfa-state={state}
          className={status?.enabled ? "ok" : "warning"}>
          {status?.enabled ? t.twoStepOn
            : state === "pending" ? t.twoStepPending : t.twoStepOff}
        </p>

        {status?.locked_out && (
          <p className="error" role="alert">{t.twoStepLockedOut}</p>)}

        {status?.enabled && <dl className="version-list">
          <div><dt>{t.confirmedAt}</dt>
            <dd>{status.confirmed_at
              ? new Date(status.confirmed_at).toLocaleString() : "\u2014"}</dd>
          </div>
          <div><dt>{t.recoveryRemaining}</dt>
            <dd>{status.recovery_codes_remaining ?? 0}</dd></div>
        </dl>}

        {!status?.enabled && !enrolment && (
          <button className="primary" data-act="mfa-enroll" disabled={busy}
            onClick={() => void begin()}>{t.startEnrolment}</button>)}

        {enrolment && <div className="stack">
          <p className="warning" role="status">{t.secretOnce}</p>
          <label>{t.setupKey}
            <input readOnly value={enrolment.secret}
              data-mfa="secret" /></label>
          <label>{t.provisioningUri}
            <input readOnly value={enrolment.provisioning_uri}
              data-mfa="uri" /></label>
          <label>{t.authenticatorCode}
            <input inputMode="numeric" autoComplete="one-time-code"
              data-mfa="code" value={code}
              onChange={(e) => setCode(e.target.value)} /></label>
          <button className="primary" data-act="mfa-confirm"
            disabled={busy || code.trim().length < 6}
            onClick={() => void confirm()}>{t.confirmCode}</button>
        </div>}

        {recovery && <div className="panel">
          <h3>{t.recoveryCodesTitle}</h3>
          <p className="warning" role="status">{t.recoveryCodesNote}</p>
          <ul data-mfa="recovery">
            {recovery.map((c) => <li key={c}><code>{c}</code></li>)}
          </ul>
        </div>}

        {status?.enabled && role === "admin" && <div className="stack">
          <p className="tagline">{t.turnOffWarning}</p>
          <button data-act="mfa-reset" disabled={busy}
            onClick={() => void turnOff()}>{t.turnOffTwoStep}</button>
        </div>}

        {!status?.enabled && (
          <p className="tagline">{t.mfaNotRequiredHere}</p>)}
      </section>
    </div>
  );
}
