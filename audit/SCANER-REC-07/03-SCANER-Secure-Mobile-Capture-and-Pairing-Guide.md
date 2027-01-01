# SCANER — Secure Mobile Capture and Pairing Guide

Written for the engineer maintaining the capture surface and for the
reviewer checking that its security claims are structural rather than
procedural.

---

## 1. Two applications, on purpose

```
  main SCANER backend (127.0.0.1, local-only, unchanged)
    └── mobile/router.py      the DESKTOP half — operator controls
          GET  /api/v1/mobile/lan                 measured state
          POST /api/v1/mobile/lan/enable|disable
          GET  /api/v1/mobile/ca-certificate      public CA only
          POST /api/v1/mobile/pairings            create a pairing
          POST /api/v1/mobile/pairings/{id}/qr.png
          GET  /api/v1/mobile/pairings
          POST /api/v1/mobile/pairings/{id}/approve|reject|revoke
          GET  /api/v1/mobile/incoming[/{batch}]
          POST /api/v1/mobile/incoming/{batch}/accept|reject

  capture service (separate ASGI app, HTTPS, started only on request)
    └── mobile/capture_app.py   the PHONE half — ten routes, nothing else
          GET  /  and  /c                         the capture page
          POST /api/pair/request                  "may I?"
          POST /api/pair/claim                    collect the credential once
          POST /api/batches
          PUT  /api/batches/{id}/pages/{n}
          DELETE /api/batches/{id}/pages/{n}
          POST /api/batches/{id}/order
          POST /api/batches/{id}/complete
          GET  /api/health
```

Section 6.1 says not to expose the complete backend to enable capture. The
capture service is a different application: no session middleware, no
authentication cookies, no admin surface, no document surface, no route that
is not in the list above. `docs_url`, `redoc_url` and `openapi_url` are all
`None`. A desktop session is worth nothing on that port, and a 404 on every
backend path is asserted by test rather than assumed from configuration.

---

## 2. Two secrets, and why

| Secret | Where it lives | What it can do |
|---|---|---|
| **Request secret** | In the QR code, in the URL fragment | Ask to pair. That is all. |
| **Capture credential** | Minted at approval, staged in memory for the phone's next poll | Open a batch, upload pages, complete a transfer |

The request secret cannot transfer anything —
`test_the_request_secret_cannot_transfer_anything` asserts it. So "a QR code
is not permission to access the document vault" is enforced by there being
two different secrets, not by a check somebody could forget.

Only hashes are stored. The capture credential is
`secrets.token_urlsafe(32)`, handed out exactly once through
`/api/pair/claim`, and `forget_credential` removes it from the staging dict
after that. The desktop that approves the pairing never receives it:
the approve response carries `credential_returned: false`.

### The pairing dance, in order

1. Operator enables capture for a window (default 20 minutes, max 120).
2. Operator creates a pairing. Status: `awaiting_device`. TTL 10 minutes.
3. The QR is fetched by **POST** (the code travels in the body) and rendered
   from a blob, so it never enters the desktop browser's history or network
   log. A GET with the code in the query string is not a route — that was
   F-MOB-009, found and fixed inside this batch.
4. The phone opens the URL. The secret is in the fragment, so it is never
   sent to the server in a request line; the page reads
   `location.hash` and immediately clears it with `history.replaceState`.
5. The phone calls `/api/pair/request`. Status: `pending_approval`. A
   hashed device fingerprint and a derived short label (`Android phone
   (Chrome)`) are stored — not the user agent.
6. **The desktop independently sees the request.** The operator approves or
   refuses there. There is no route by which the phone could approve itself;
   `test_the_capture_page_does_not_approve_its_own_pairing` extracts the
   `/api/...` paths the page actually requests and asserts none of them
   contains "approve" or "confirm".
7. Approval mints the capture credential. Status: `approved`.
8. The phone polls, collects the credential once, and can transfer.

### Terminal means terminal

`rejected`, `revoked` and `expired` are terminal. `approve_pairing` refuses
them with 409 `mobile.pairing_not_approvable`, and revocation clears the
capture credential and its expiry as well as the status. Before this,
`confirm_pairing` assigned `status = "confirmed"` without reading the
current status, so revoke-then-confirm restored a revoked pairing
(F-MOB-008, P0).

Switching capture off revokes every approved pairing and forgets every
staged credential.

---

## 3. Transport

`mobile/tls.py` issues a workspace CA (`SECP256R1`, 825 days,
`BasicConstraints(ca=True, path_length=0)`) and a short-lived leaf (14 days,
SAN as `IPAddress` for an IP or `DNSName` otherwise, EKU `serverAuth`).

**There is no plaintext fallback.** `lan.enable()` issues TLS *first*; if
the private key cannot be protected, it raises 500
`mobile.tls_key_not_protected` and no listener starts. `_restrict()` does not
merely set an owner-only ACL, it reads it back through `icacls` and reports
which of five states it achieved. `ca_pem()` returns the CA certificate only;
the private key has no route.

Nothing here disables certificate validation and nothing tells an operator
to click through a warning. If trusted transport cannot be established,
capture stays disabled — which is section 6.2's instruction, not a
convenience.

### How the verification was proved to be real

The runtime journey does three things in sequence:

1. A client with a **default trust store** — which does not contain the
   workspace CA — is refused.
2. The same client, given the CA, connects.
3. Plain HTTP on the same port is refused.

Step 1 is the one that matters. A journey that only shows step 2 shows that
a connection succeeded, not that anything was verified.

### What has not been done

No handset has paired. The journey's client is Python's `ssl` with
`check_hostname=True` and `verify_mode=CERT_REQUIRED`, on loopback. This
machine is on a network Windows classifies **Public**, the session is not
elevated, and section 6.2 forbids automatic firewall modification — so no
inbound rule exists for the capture port and no device on the LAN could
reach it. No public tunnel, cloud relay or router change was made or
attempted.

---

## 4. Upload protection

| Guard | Behaviour |
|---|---|
| Declared `Content-Length` over `MAX_PAGE_BYTES` (12 MB) | Refused before a byte is read |
| Non-numeric `Content-Length` | Refused outright |
| Chunked body with no declared length | Stream cut mid-read at the limit |
| Empty body | Refused |
| Wrong signature | Refused by `validate_upload`'s `MAGIC` list |
| A valid PDF | Refused: 415 `mobile.not_an_image` — capture is images |
| A PNG named `.jpg` | Judged by its bytes |
| Page number outside the declared range | Refused |
| Identical resend | Idempotent on sha256 |
| Concurrent uploads | Positions preserved |
| Rate limits | `pair` 10/min, `upload` 60/min, `poll` 120/min, `page` 30/min |

Nothing unbounded is buffered before validation. Over real TLS an oversized
body arrives at the sender as a closed connection, because the server stopped
reading — draining the rest of it so a tidy 413 could be written *is* the
resource exhaustion the limit exists to prevent.

The rate limiter is a process-global deque map, which is correct in
production and poisonous across tests; `test_mobile.py` has an autouse
fixture that clears it. That is a test-isolation fix, not a weakening.

---

## 5. The capture page

Self-contained HTML, CSS and JavaScript in `_PAGE`. No framework, no
external request, no remote code. CSP is `default-src 'none';
frame-ancestors 'none'`, plus `Referrer-Policy: no-referrer`,
`X-Content-Type-Options`, `Cache-Control: no-store`, `X-Frame-Options: DENY`.

It reads the secret from the fragment and clears it, asks to pair, polls for
approval, accepts camera and gallery input, **iterates over every selected
file** rather than taking the first, previews each page, supports retake,
rotate, reorder and delete before transfer, rotates bytes through a canvas,
uploads sequentially with per-page retry, and reports progress.

**No browser has executed this JavaScript.** Its behaviour is asserted
against its source and against the request paths it contains. That is
F-MOB-006's remaining step.

---

## 6. The desktop review queue

A completed transfer appears in `GET /api/v1/mobile/incoming` with the
device label, the session, the capture timestamp, the page count and order,
per-page thumbnails, a retaken flag per page, a short-transfer flag, and
`verified: false`.

Accepting promotes each page's `document_type` to `scan` and sets
`review_status: accepted`. It does **not** set verified, does not attach
anything to a profile, and does not make any value reusable. A captured or
accepted document remains unverified until the established human
verification workflow completes — `test_accepting_enters_the_pipeline_but_
verifies_nothing` and the runtime journey both assert it, and the UI carries
a standing note saying so where the operator can see it.

Rejecting withdraws the pages. A reviewed batch cannot be reviewed twice.

---

## 7. Operating it

**Enable:** Devices tab → Mobile capture → choose an address → Enable. The
window counts down and capture stops on its own.

**Pair:** Create pairing code → the QR appears → scan it with the phone's
camera → the phone asks → approve on the desktop.

**Revoke:** Paired devices → Revoke. It cannot be approved back into life.

**Disable:** Switching capture off stops the listener, revokes every
approved pairing and forgets every staged credential.

**If the phone cannot reach the address:** that is the expected state on this
machine. The capture port has no inbound firewall rule, and adding one needs
elevation and separate approval under section 6.2. See deliverable 09.
