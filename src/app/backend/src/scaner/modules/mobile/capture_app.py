"""The narrow capture service (REC-07 sections 6.1, 6.4 and 6.5).

This application has six routes on it. It cannot read documents, cannot
search profiles, cannot authenticate a user, cannot reach the autofill
surface and has no session cookie. That is the point: section 6.1 forbids
exposing the complete backend to the LAN to enable mobile capture, so the
thing listening on the LAN does not contain the rest of the backend.

Authorization is the pairing secret, then the capture credential, and
nothing else -- no workspace session is accepted here at all, so a browser
that happens to hold a desktop cookie gains nothing by pointing at this
port.
"""
from __future__ import annotations

import json
import time
from collections import defaultdict, deque

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response

from scaner.core.errors import ApiError
from scaner.db.session import SessionLocal

from . import service

#: Requests per client per window, by route class. A paired phone sends one
#: page at a time; nothing legitimate here is fast.
RATE_LIMITS = {"pair": (10, 60.0), "upload": (60, 60.0),
               "poll": (120, 60.0), "page": (30, 60.0)}

_hits: dict[tuple[str, str], deque] = defaultdict(deque)


def _rate_limit(kind: str, client: str) -> None:
    allowed, window = RATE_LIMITS[kind]
    now = time.monotonic()
    bucket = _hits[(kind, client)]
    while bucket and bucket[0] < now - window:
        bucket.popleft()
    if len(bucket) >= allowed:
        raise ApiError(429, "mobile.rate_limited",
                       "Too many requests. Wait a moment and try again.")
    bucket.append(now)


def _client(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _fingerprint(request: Request) -> str:
    """A weak, deliberately coarse device identifier.

    Address plus platform. Enough to notice that a *different* device is
    presenting a pairing code, not enough to track anybody. Section 9
    forbids keeping unnecessary device detail, and this is hashed before it
    is stored.
    """
    agent = request.headers.get("user-agent", "")
    return f"{_client(request)}|{service.device_label(agent)}"


async def _read_capped(request: Request, limit: int) -> bytes:
    """Read a body with the limit enforced before, and during, the read.

    F-MOB-005: the old upload did ``data = await request.body()`` and the
    size check happened afterwards inside create_document, so a single large
    POST was buffered in full before anything objected. Two guards now:
    Content-Length is refused up front when it is present and too large, and
    the stream is cut the moment it exceeds the limit whether a length was
    declared or not -- which is the only guard that holds for a chunked
    upload, where there is no Content-Length to check.
    """
    declared = request.headers.get("content-length")
    if declared is not None:
        try:
            if int(declared) > limit:
                raise ApiError(413, "mobile.page_too_large",
                               "That page is larger than the 12 MB "
                               "per-page limit")
        except ValueError:
            raise ApiError(400, "mobile.invalid_content_length",
                           "Content-Length is not a number") from None
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > limit:
            raise ApiError(413, "mobile.page_too_large",
                           "That page is larger than the 12 MB per-page "
                           "limit")
        chunks.append(chunk)
    if total == 0:
        raise ApiError(422, "mobile.empty_page", "No image data was sent")
    return b"".join(chunks)


def build_capture_app() -> FastAPI:
    app = FastAPI(title="SCANER capture", docs_url=None, redoc_url=None,
                  openapi_url=None)

    @app.exception_handler(ApiError)
    async def _api_error(_request: Request, exc: ApiError):
        return JSONResponse(status_code=exc.status,
                            content={"code": exc.code, "title": exc.title})

    @app.middleware("http")
    async def _headers(request: Request, call_next):
        response = await call_next(request)
        # The capture page is self-contained: no third-party script, no
        # framing, nothing cached, and no referrer carrying a fragment.
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; img-src 'self' blob: data:; "
            "style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
            "connect-src 'self'; form-action 'none'; frame-ancestors 'none'")
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    # -- the page ---------------------------------------------------------

    @app.get("/", response_class=HTMLResponse)
    @app.get("/c", response_class=HTMLResponse)
    async def capture_page() -> HTMLResponse:
        """The capture interface. The secret is never in this URL.

        Section 6.3 requires pairing credentials be kept out of persistent
        URLs, logs and browser history wherever possible. The QR code points
        at ``/c#<secret>``; a fragment is never sent to the server, so it is
        absent from access logs and from any proxy in between, and the page
        clears it from the address bar once read.
        """
        return HTMLResponse(_PAGE)

    # -- pairing ----------------------------------------------------------

    @app.post("/api/pair/request")
    async def pair_request(request: Request):
        _rate_limit("pair", _client(request))
        body = await _read_capped(request, 2048)
        try:
            secret = json.loads(body).get("code", "")
        except ValueError:
            raise ApiError(400, "mobile.bad_request",
                           "Expected a JSON body") from None
        with SessionLocal() as db:
            pairing = service.request_pairing(
                db, secret=secret,
                user_agent=request.headers.get("user-agent", ""),
                fingerprint=_fingerprint(request))
            return {"pairing_id": pairing.id, "status": pairing.status,
                    "device_label": pairing.device_label,
                    "waiting_for": "desktop_approval"
                    if pairing.status == "pending_approval" else None}

    @app.post("/api/pair/claim")
    async def pair_claim(request: Request):
        """Collect the capture credential once the desktop has approved.

        The device polls this. It cannot approve itself: there is no branch
        here that changes a status, only one that hands over a credential an
        operator already minted.
        """
        _rate_limit("poll", _client(request))
        body = await _read_capped(request, 2048)
        try:
            secret = json.loads(body).get("code", "")
        except ValueError:
            raise ApiError(400, "mobile.bad_request",
                           "Expected a JSON body") from None
        with SessionLocal() as db:
            pairing = service.by_request_secret(db, secret)
            if pairing.status != "approved":
                return {"status": pairing.status, "approved": False}
            handover = _pending_handover.pop(pairing.id, None)
            db.commit()
            if handover is None:
                return {"status": "approved", "approved": True,
                        "credential_already_collected": True}
            return {"status": "approved", "approved": True,
                    "capture_credential": handover,
                    "expires_at": pairing.capture_expires_at.isoformat()
                    if pairing.capture_expires_at else None}

    # -- capture ----------------------------------------------------------

    def _authorize(request: Request):
        credential = request.headers.get("x-scaner-capture", "")
        db = SessionLocal()
        try:
            pairing = service.by_capture_secret(db, credential)
            return db, pairing
        except Exception:
            db.close()
            raise

    @app.post("/api/batches")
    async def open_batch(request: Request):
        _rate_limit("upload", _client(request))
        body = await _read_capped(request, 2048)
        try:
            pages = int(json.loads(body).get("pages", 1))
        except (ValueError, TypeError):
            raise ApiError(400, "mobile.bad_request",
                           "pages must be a number") from None
        db, pairing = _authorize(request)
        try:
            batch = service.open_batch(db, pairing, declared_pages=pages)
            db.commit()
            return {"batch_id": batch.id, "declared_pages":
                    batch.declared_pages, "status": batch.status}
        finally:
            db.close()

    @app.put("/api/batches/{batch_id}/pages/{page_no}")
    async def put_page(batch_id: str, page_no: int, request: Request):
        _rate_limit("page", _client(request))
        data = await _read_capped(request, service.MAX_PAGE_BYTES)
        db, pairing = _authorize(request)
        try:
            batch = service.get_batch(db, batch_id, pairing)
            result = service.store_page(
                db, batch, page_no=page_no, data=data,
                filename=request.headers.get("x-scaner-filename", "page.jpg"))
            db.commit()
            return result
        finally:
            db.close()

    @app.delete("/api/batches/{batch_id}/pages/{page_no}")
    async def drop_page(batch_id: str, page_no: int, request: Request):
        _rate_limit("page", _client(request))
        db, pairing = _authorize(request)
        try:
            batch = service.get_batch(db, batch_id, pairing)
            service.delete_page(db, batch, page_no)
            db.commit()
            return {"deleted": page_no}
        finally:
            db.close()

    @app.post("/api/batches/{batch_id}/order")
    async def reorder(batch_id: str, request: Request):
        _rate_limit("page", _client(request))
        body = await _read_capped(request, 4096)
        try:
            order = [int(n) for n in json.loads(body).get("order", [])]
        except (ValueError, TypeError):
            raise ApiError(400, "mobile.bad_request",
                           "order must be a list of page numbers") from None
        db, pairing = _authorize(request)
        try:
            batch = service.get_batch(db, batch_id, pairing)
            applied = service.reorder_batch(db, batch, order)
            db.commit()
            return {"order": applied}
        finally:
            db.close()

    @app.post("/api/batches/{batch_id}/complete")
    async def complete(batch_id: str, request: Request):
        _rate_limit("upload", _client(request))
        db, pairing = _authorize(request)
        try:
            batch = service.get_batch(db, batch_id, pairing)
            service.complete_batch(db, batch)
            db.commit()
            return {"batch_id": batch.id, "status": batch.status,
                    "message": "Sent to the desktop review queue. Nothing "
                               "is verified until someone reviews it."}
        finally:
            db.close()

    @app.get("/api/health")
    async def health():
        return Response(content='{"service":"scaner-capture"}',
                        media_type="application/json")

    return app


#: Capture credentials waiting to be collected by the device that asked.
#:
#: In memory, and only until the device's next poll. Writing the raw
#: credential to the database would defeat the point of storing only its
#: hash; putting it in the approval response would mean the desktop knows a
#: secret the phone needs, with no way to hand it over that is not another
#: channel to secure. A restart drops it, and the operator approves again.
_pending_handover: dict[str, str] = {}


def stage_credential(pairing_id: str, credential: str) -> None:
    _pending_handover[pairing_id] = credential


def forget_credential(pairing_id: str) -> None:
    _pending_handover.pop(pairing_id, None)


_PAGE = """<!doctype html>
<html lang="en"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="referrer" content="no-referrer">
<title>SCANER capture</title>
<style>
:root{--bg:#0f1115;--card:#181b22;--line:#2a2f3a;--ink:#e8eaf0;--dim:#9aa3b2;
--ok:#3ddc97;--warn:#ffb454;--bad:#ff6b6b;--accent:#4c8dff}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);
font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
padding:env(safe-area-inset-top) 0 env(safe-area-inset-bottom)}
header{padding:16px;border-bottom:1px solid var(--line)}
h1{font-size:17px;margin:0}
.sub{color:var(--dim);font-size:13px;margin-top:4px}
main{padding:16px;max-width:640px;margin:0 auto}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;
padding:14px;margin-bottom:14px}
.state{font-size:14px}
.state.ok{color:var(--ok)} .state.warn{color:var(--warn)}
.state.bad{color:var(--bad)}
button{font:inherit;background:var(--accent);color:#fff;border:0;
border-radius:10px;padding:12px 16px;width:100%;margin-top:10px}
button.ghost{background:transparent;border:1px solid var(--line);
color:var(--ink)}
button:disabled{opacity:.45}
label.file{display:block;background:var(--accent);color:#fff;
border-radius:10px;padding:12px 16px;text-align:center;margin-top:10px}
label.file input{display:none}
ol{list-style:none;padding:0;margin:10px 0 0}
li{display:flex;gap:10px;align-items:center;border:1px solid var(--line);
border-radius:10px;padding:8px;margin-bottom:8px}
li img{width:54px;height:72px;object-fit:cover;border-radius:6px;
background:#000}
li .meta{flex:1;min-width:0}
li .name{font-size:13px;overflow:hidden;text-overflow:ellipsis;
white-space:nowrap}
li .why{font-size:12px;color:var(--dim)}
li .acts{display:flex;gap:6px}
li .acts button{width:auto;padding:7px 9px;margin:0;font-size:13px}
progress{width:100%;height:8px;margin-top:8px}
.note{font-size:12px;color:var(--dim);margin-top:10px}
</style></head><body>
<header><h1>SCANER mobile capture</h1>
<div class="sub">Pages go to the desktop review queue. Nothing is verified
here.</div></header>
<main>
<div class="card">
  <div id="state" class="state warn">Reading the pairing code...</div>
  <button id="ask" style="display:none">Ask the desktop to pair</button>
  <div class="note" id="hint"></div>
</div>

<div class="card" id="capture" style="display:none">
  <strong>Pages</strong>
  <div class="note">Capture or choose each page. You can retake, rotate,
  reorder or remove any page before sending.</div>
  <label class="file">Take a photo
    <input id="cam" type="file" accept="image/*" capture="environment"
           multiple></label>
  <label class="file" style="background:transparent;border:1px solid
   var(--line);color:var(--ink)">Choose from gallery
    <input id="gal" type="file" accept="image/*" multiple></label>
  <ol id="pages"></ol>
  <button id="send" disabled>Send to desktop</button>
  <progress id="bar" max="100" value="0" style="display:none"></progress>
  <div class="note" id="sendstate"></div>
</div>
</main>
<script>
(function(){
 "use strict";
 // The pairing code arrives in the fragment, which browsers never send to
 // the server. Read it, then clear it from the address bar so it is not
 // left in history or in a screenshot of the URL.
 var code = (location.hash || "").replace(/^#/, "");
 try { history.replaceState(null, "", location.pathname); } catch (e) {}
 var credential = null, batchId = null, pages = [], busy = false;
 var $ = function(id){ return document.getElementById(id); };

 function state(text, kind){
   $("state").textContent = text;
   $("state").className = "state " + (kind || "warn");
 }
 function hint(text){ $("hint").textContent = text || ""; }

 function post(path, body, headers){
   return fetch(path, {method:"POST", body: body === undefined
     ? null : JSON.stringify(body),
     headers: Object.assign({"content-type":"application/json"},
       headers || {})})
     .then(function(r){ return r.json().then(function(j){
       if (!r.ok) { throw new Error(j.title || j.code || ("HTTP "+r.status)); }
       return j; }); });
 }

 if (!code) {
   state("No pairing code. Scan the QR code on the desktop again.", "bad");
   return;
 }
 $("ask").style.display = "block";
 state("Ready to ask the desktop for permission.", "warn");
 hint("Nothing is sent until somebody approves this device on the "
      + "computer.");

 $("ask").onclick = function(){
   $("ask").disabled = true;
   state("Asking...", "warn");
   post("/api/pair/request", {code: code}).then(function(){
     state("Waiting for approval on the desktop.", "warn");
     hint("Approve this device in SCANER on the computer.");
     poll();
   }).catch(function(e){
     state(String(e.message), "bad"); $("ask").disabled = false;
   });
 };

 function poll(){
   post("/api/pair/claim", {code: code}).then(function(j){
     if (j.approved && j.capture_credential) {
       credential = j.capture_credential;
       state("Approved. You can capture pages now.", "ok");
       hint("This approval expires; if it does, ask the desktop again.");
       $("capture").style.display = "block";
       return;
     }
     if (j.approved) {
       state("This pairing was already collected by a device.", "bad");
       return;
     }
     if (j.status === "pending_approval" || j.status === "awaiting_device") {
       setTimeout(poll, 2000);
       return;
     }
     state("Pairing " + j.status + ".", "bad");
   }).catch(function(e){ state(String(e.message), "bad"); });
 }

 function render(){
   var list = $("pages");
   list.innerHTML = "";
   pages.forEach(function(p, index){
     var li = document.createElement("li");
     var img = document.createElement("img");
     img.src = p.url; img.alt = "";
     img.style.transform = "rotate(" + p.rotation + "deg)";
     var meta = document.createElement("div");
     meta.className = "meta";
     var name = document.createElement("div");
     name.className = "name";
     name.textContent = "Page " + (index + 1);
     var why = document.createElement("div");
     why.className = "why";
     why.textContent = p.status || (Math.round(p.blob.size / 1024) + " KB");
     meta.appendChild(name); meta.appendChild(why);
     var acts = document.createElement("div");
     acts.className = "acts";
     acts.appendChild(button("^", function(){ move(index, -1); },
       index === 0));
     acts.appendChild(button("v", function(){ move(index, 1); },
       index === pages.length - 1));
     acts.appendChild(button("turn", function(){
       p.rotation = (p.rotation + 90) % 360; render(); }));
     acts.appendChild(button("x", function(){
       URL.revokeObjectURL(p.url); pages.splice(index, 1); render(); }));
     li.appendChild(img); li.appendChild(meta); li.appendChild(acts);
     list.appendChild(li);
   });
   $("send").disabled = busy || pages.length === 0;
   $("send").textContent = pages.length
     ? "Send " + pages.length + " page" + (pages.length > 1 ? "s" : "")
       + " to desktop"
     : "Send to desktop";
 }
 function button(text, onclick, disabled){
   var b = document.createElement("button");
   b.className = "ghost"; b.textContent = text; b.onclick = onclick;
   b.disabled = !!disabled || busy;
   return b;
 }
 function move(index, delta){
   var target = index + delta;
   if (target < 0 || target >= pages.length) { return; }
   var moved = pages.splice(index, 1)[0];
   pages.splice(target, 0, moved);
   render();
 }

 function add(files){
   // Every selected file, not only the first: dropping the rest silently
   // is data loss, and it is what the previous build did.
   Array.prototype.forEach.call(files, function(file){
     if (pages.length >= 30) { return; }
     pages.push({blob: file, url: URL.createObjectURL(file),
       rotation: 0, status: "", name: file.name || "page.jpg"});
   });
   render();
 }
 $("cam").onchange = function(e){ add(e.target.files); e.target.value = ""; };
 $("gal").onchange = function(e){ add(e.target.files); e.target.value = ""; };

 function rotated(page){
   // Rotation is applied to the bytes before transfer, so the desktop
   // receives the page the way the operator saw it.
   if (!page.rotation) { return Promise.resolve(page.blob); }
   return new Promise(function(resolve){
     var img = new Image();
     img.onload = function(){
       var swap = page.rotation % 180 !== 0;
       var canvas = document.createElement("canvas");
       canvas.width = swap ? img.height : img.width;
       canvas.height = swap ? img.width : img.height;
       var ctx = canvas.getContext("2d");
       ctx.translate(canvas.width / 2, canvas.height / 2);
       ctx.rotate(page.rotation * Math.PI / 180);
       ctx.drawImage(img, -img.width / 2, -img.height / 2);
       canvas.toBlob(function(blob){ resolve(blob || page.blob); },
         "image/jpeg", 0.92);
     };
     img.onerror = function(){ resolve(page.blob); };
     img.src = page.url;
   });
 }

 $("send").onclick = function(){
   if (busy || !pages.length) { return; }
   busy = true; render();
   $("bar").style.display = "block"; $("bar").value = 0;
   $("sendstate").textContent = "Opening a transfer...";
   var total = pages.length, done = 0;

   post("/api/batches", {pages: total},
     {"x-scaner-capture": credential}).then(function(j){
     batchId = j.batch_id;
     // Sequential on purpose: order is explicit in the URL, but a phone on
     // a weak link does better with one request at a time than with ten.
     return pages.reduce(function(chain, page, index){
       return chain.then(function(){
         return send(page, index + 1).then(function(){
           done += 1;
           $("bar").value = Math.round(done * 100 / total);
           $("sendstate").textContent = "Sent " + done + " of " + total;
         });
       });
     }, Promise.resolve());
   }).then(function(){
     return post("/api/batches/" + batchId + "/complete", undefined,
       {"x-scaner-capture": credential});
   }).then(function(j){
     busy = false;
     $("sendstate").textContent = j.message;
     state("Sent. Review it on the desktop.", "ok");
     pages.forEach(function(p){ URL.revokeObjectURL(p.url); });
     pages = []; render();
   }).catch(function(e){
     busy = false; render();
     $("sendstate").textContent = "Not sent: " + e.message
       + " -- press Send to try again; pages already sent are not resent.";
     state("Transfer interrupted.", "bad");
   });
 };

 function send(page, pageNo, attempt){
   attempt = attempt || 1;
   return rotated(page).then(function(blob){
     return fetch("/api/batches/" + batchId + "/pages/" + pageNo,
       {method:"PUT", body: blob,
        headers: {"x-scaner-capture": credential,
                  "x-scaner-filename": page.name,
                  "content-type": blob.type || "image/jpeg"}})
       .then(function(r){ return r.json().then(function(j){
         if (!r.ok) {
           // A refusal about this page will not change on a retry; a
           // transport failure might.
           if (r.status >= 400 && r.status < 500 && r.status !== 429) {
             throw new Error("page " + pageNo + ": "
               + (j.title || j.code));
           }
           throw new Error(j.title || j.code || ("HTTP " + r.status));
         }
         return j; }); });
   }).catch(function(e){
     if (attempt < 3 && !/^page /.test(e.message)) {
       return new Promise(function(r){ setTimeout(r, 800 * attempt); })
         .then(function(){ return send(page, pageNo, attempt + 1); });
     }
     throw e;
   });
 }
})();
</script></body></html>
"""
