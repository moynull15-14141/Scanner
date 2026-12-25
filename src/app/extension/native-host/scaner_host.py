#!/usr/bin/env python3
"""SCANER native-messaging host: forwards extension requests to the
authenticated local service. Scoped, expiring extension token is read from a local file
written by the desktop app; never embedded in the extension.
Unrestricted web session tokens are never persisted here."""
import json
import os
import struct
import sys
import urllib.request
from pathlib import Path


def read_message():
    raw = sys.stdin.buffer.read(4)
    if not raw:
        return None
    length = struct.unpack("=I", raw)[0]
    return json.loads(sys.stdin.buffer.read(length))


def send_message(message):
    data = json.dumps(message).encode()
    sys.stdout.buffer.write(struct.pack("=I", len(data)) + data)
    sys.stdout.buffer.flush()


def main():
    token_file = Path(os.environ.get(
        "SCANER_SESSION_FILE",
        Path.home() / ".scaner" / "session.json"))
    session = json.loads(token_file.read_text()) if token_file.exists() else {}
    while True:
        message = read_message()
        if message is None:
            break
        action = message.pop("action", "")
        endpoint = {"extension_preview": "/api/v1/forms/extension/preview",
                    "extension_confirm": "/api/v1/forms/extension/confirm"
                    }.get(action)
        if not endpoint or not session.get("extension_token"):
            send_message({"error": "not_authenticated"})
            continue
        request = urllib.request.Request(
            "http://127.0.0.1:8765" + endpoint,
            data=json.dumps(message).encode(),
            headers={"Content-Type": "application/json",
                     "Authorization": "Bearer " + session["extension_token"]})
        try:
            with urllib.request.urlopen(request) as response:
                send_message(json.loads(response.read()))
        except Exception as exc:  # noqa: BLE001
            send_message({"error": str(exc)})


if __name__ == "__main__":
    main()
