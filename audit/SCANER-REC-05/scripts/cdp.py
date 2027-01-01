"""A WebSocket and Chrome DevTools Protocol client built from the standard library.

REC-04 recorded "manual UI verification blocked" and REC-05 section 6 says not
to repeat that gap. The obstacle was never the browser -- Chrome 159 and Edge
159 are both installed -- it was that driving one normally means installing
Playwright or Selenium, and installing software needs the owner's authorization.

So this drives the browsers that are already here, over the debugging protocol
they already speak, using nothing that is not in Python 3.12. It is about 200
lines because that is all a client needs: WebSocket is a handshake, a frame
header, and a mask.

What it is not: a general-purpose automation library. It implements the subset
REC-05 needs and will raise on anything else rather than appear to work.
"""
import base64
import hashlib
import json
import os
import random
import re
import shutil
import socket
import struct
import subprocess
import sys
import time
import urllib.request

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class ProtocolError(RuntimeError):
    pass


class WebSocket:
    """Client side of RFC 6455, enough of it to carry CDP.

    CDP messages are text frames, often large (a screenshot is a megabyte of
    base64), so continuation frames and the 64-bit length are both real cases
    here rather than completeness for its own sake.
    """

    def __init__(self, url, timeout=30.0):
        match = re.match(r"ws://([^:/]+):(\d+)(/.*)$", url)
        if not match:
            raise ValueError(f"not a ws:// url: {url}")
        host, port, path = match.group(1), int(match.group(2)), match.group(3)
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.settimeout(timeout)
        self._buf = b""
        self._handshake(host, port, path)

    def _handshake(self, host, port, path):
        key = base64.b64encode(os.urandom(16)).decode()
        request = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(request.encode())
        while b"\r\n\r\n" not in self._buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ProtocolError("connection closed during handshake")
            self._buf += chunk
        head, self._buf = self._buf.split(b"\r\n\r\n", 1)
        head = head.decode("latin-1")
        if "101" not in head.split("\r\n")[0]:
            raise ProtocolError(f"upgrade refused: {head.splitlines()[0]}")
        expect = base64.b64encode(
            hashlib.sha1((key + GUID).encode()).digest()).decode()
        got = re.search(r"Sec-WebSocket-Accept:\s*(\S+)", head, re.I)
        if not got or got.group(1) != expect:
            raise ProtocolError("server accept key did not verify")

    def _read(self, n):
        while len(self._buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ProtocolError("connection closed mid-frame")
            self._buf += chunk
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def send(self, text):
        payload = text.encode()
        head = bytes([0x81])          # FIN + text
        length = len(payload)
        if length < 126:
            head += bytes([0x80 | length])
        elif length < 65536:
            head += bytes([0x80 | 126]) + struct.pack("!H", length)
        else:
            head += bytes([0x80 | 127]) + struct.pack("!Q", length)
        # A client MUST mask. Chrome closes the connection if it does not.
        mask = os.urandom(4)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(head + mask + masked)

    def recv(self):
        """One complete message, reassembling continuation frames."""
        chunks = []
        while True:
            first, second = self._read(2)
            fin = first & 0x80
            opcode = first & 0x0F
            length = second & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._read(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._read(8))[0]
            if second & 0x80:
                raise ProtocolError("server frame was masked")
            data = self._read(length) if length else b""
            if opcode == 0x8:
                raise ProtocolError("browser closed the connection")
            if opcode == 0x9:                       # ping -> pong
                self.sock.sendall(bytes([0x8A, 0x80]) + os.urandom(4))
                continue
            if opcode == 0xA:
                continue
            chunks.append(data)
            if fin:
                return b"".join(chunks).decode("utf-8", "replace")

    def close(self):
        try:
            self.sock.sendall(bytes([0x88, 0x80]) + os.urandom(4))
        except OSError:
            pass
        self.sock.close()


class Browser:
    """A disposable browser instance driven over CDP.

    Disposable is the point: section 8 of REC-01 forbids loading anything into
    the owner's normal profile, so every run gets a fresh --user-data-dir that
    is deleted afterwards. Nothing touches the profile they use.
    """

    def __init__(self, binary, user_data_dir, port=None, extension=None,
                 extra_args=()):
        self.binary = binary
        self.user_data_dir = user_data_dir
        self.port = port or self._free_port()
        self.extension = extension
        self.extra_args = list(extra_args)
        self.proc = None
        self.ws = None
        self._id = 0
        self._events = []

    @staticmethod
    def _free_port():
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            return s.getsockname()[1]

    def launch(self, timeout=40.0):
        os.makedirs(self.user_data_dir, exist_ok=True)
        args = [
            self.binary,
            f"--remote-debugging-port={self.port}",
            f"--user-data-dir={self.user_data_dir}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-background-networking",
            "--disable-component-update",
            "--disable-sync",
            "--no-service-autorun",
            "--password-store=basic",
            "--remote-allow-origins=*",
            "--window-size=1280,900",
        ]
        if self.extension:
            # Chrome and Edge 137+ refuse --load-extension without this flag.
            args += [
                f"--load-extension={self.extension}",
                f"--disable-extensions-except={self.extension}",
                "--enable-unsafe-extension-debugging",
                "--allowlisted-extension-id=",
            ]
        args += self.extra_args
        args.append("about:blank")
        self.proc = subprocess.Popen(
            args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        deadline = time.time() + timeout
        version = None
        while time.time() < deadline:
            try:
                version = self.http("/json/version")
                break
            except OSError:
                time.sleep(0.25)
        if version is None:
            raise ProtocolError(
                f"browser did not open a debugging port within {timeout}s")
        self.version = version
        self.ws = WebSocket(version["webSocketDebuggerUrl"])
        return version

    def http(self, path):
        url = f"http://127.0.0.1:{self.port}{path}"
        with urllib.request.urlopen(url, timeout=3) as response:
            return json.loads(response.read().decode())

    def send(self, method, params=None, session=None, timeout=30.0):
        self._id += 1
        message = {"id": self._id, "method": method, "params": params or {}}
        if session:
            message["sessionId"] = session
        self.ws.send(json.dumps(message))
        deadline = time.time() + timeout
        while time.time() < deadline:
            reply = json.loads(self.ws.recv())
            if reply.get("id") == self._id:
                if "error" in reply:
                    raise ProtocolError(
                        f"{method}: {reply['error'].get('message')}")
                return reply.get("result", {})
            self._events.append(reply)
        raise ProtocolError(f"{method}: no reply within {timeout}s")

    def events(self, name=None, drain=True):
        out = [e for e in self._events
               if name is None or e.get("method") == name]
        if drain:
            self._events = [e for e in self._events if e not in out]
        return out

    def pump(self, seconds=1.0):
        """Collect events without sending anything."""
        end = time.time() + seconds
        self.ws.sock.settimeout(0.3)
        try:
            while time.time() < end:
                try:
                    self._events.append(json.loads(self.ws.recv()))
                except (socket.timeout, TimeoutError):
                    pass
                except OSError:
                    break
        finally:
            self.ws.sock.settimeout(30.0)

    # ---------------------------------------------------------- targets

    def targets(self, kind=None):
        infos = self.send("Target.getTargets")["targetInfos"]
        return [t for t in infos if kind is None or t["type"] == kind]

    def attach(self, target_id):
        return self.send("Target.attachToTarget",
                         {"targetId": target_id, "flatten": True})["sessionId"]

    def open_page(self, url, new_window=False):
        params = {"url": url}
        if new_window:
            params["newWindow"] = True
        target = self.send("Target.createTarget", params)["targetId"]
        session = self.attach(target)
        self.send("Page.enable", session=session)
        self.send("Runtime.enable", session=session)
        # Target.createTarget opens about:blank and then navigates, so the
        # document that answers first is not the page asked for. Waiting only
        # for readyState complete returns a handle to about:blank, and anything
        # written into that document is silently discarded when the real one
        # replaces it. Wait for the address as well.
        self.wait_for_url(session, url)
        return target, session

    def wait_for_url(self, session, url, timeout=25.0):
        """Wait until the session is showing `url`, loaded."""
        wanted = url.rstrip("/")
        deadline = time.time() + timeout
        while time.time() < deadline:
            here = self.evaluate(session, "location.href") or ""
            if here.rstrip("/") == wanted and \
                    self.evaluate(session, "document.readyState") == "complete":
                return True
            time.sleep(0.2)
        return False

    def close_target(self, target_id):
        try:
            self.send("Target.closeTarget", {"targetId": target_id})
        except ProtocolError:
            pass

    def navigate(self, session, url):
        self.send("Page.navigate", {"url": url}, session=session)
        self.wait_for_load(session)

    def wait_for_load(self, session, timeout=20.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            state = self.evaluate(session, "document.readyState")
            if state == "complete":
                return True
            time.sleep(0.2)
        return False

    def evaluate(self, session, expression, await_promise=False):
        result = self.send("Runtime.evaluate", {
            "expression": expression,
            "returnByValue": True,
            "awaitPromise": await_promise,
            "userGesture": True,
        }, session=session)
        if "exceptionDetails" in result:
            detail = result["exceptionDetails"]
            text = detail.get("exception", {}).get("description") \
                or detail.get("text")
            raise ProtocolError(f"page threw: {text}")
        return result.get("result", {}).get("value")

    def screenshot(self, session, path):
        data = self.send("Page.captureScreenshot",
                         {"format": "png"}, session=session)["data"]
        with open(path, "wb") as handle:
            handle.write(base64.b64decode(data))
        return path

    def close(self):
        if self.ws:
            try:
                self.ws.close()
            except OSError:
                pass
        if self.proc:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=10)

    def discard_profile(self):
        """Remove the disposable profile. Best effort: Windows holds locks."""
        for _ in range(5):
            try:
                shutil.rmtree(self.user_data_dir)
                return True
            except OSError:
                time.sleep(1.0)
        return False


EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"


def available():
    return [p for p in (EDGE, CHROME) if os.path.exists(p)]


if __name__ == "__main__":
    # Smoke test: can we drive an installed browser at all?
    import tempfile
    binary = sys.argv[1] if len(sys.argv) > 1 else available()[0]
    profile = tempfile.mkdtemp(prefix="scaner-cdp-smoke-")
    browser = Browser(binary, profile)
    try:
        info = browser.launch()
        print("browser:", info["Browser"])
        print("protocol:", info["Protocol-Version"])
        _, session = browser.open_page("about:blank")
        browser.evaluate(session, "document.title = 'SCANER CDP smoke test'")
        print("title:", browser.evaluate(session, "document.title"))
        print("arithmetic:", browser.evaluate(session, "6 * 7"))
        print("OK")
    finally:
        browser.close()
        browser.discard_profile()
