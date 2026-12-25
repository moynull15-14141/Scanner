import json
import logging
import sys

SENSITIVE = ("password", "token", "secret", "key", "authorization", "cookie")


class JsonFormatter(logging.Formatter):
    def format(self, record):
        payload = {"level": record.levelname, "logger": record.name,
                   "message": record.getMessage()}
        for field in ("request_id", "path", "status", "job_id", "user_id"):
            if hasattr(record, field):
                payload[field] = getattr(record, field)
        text = json.dumps(payload)
        # Defence in depth: never emit obvious sensitive assignments.
        for word in SENSITIVE:
            if f"{word}=" in text.lower():
                text = text.replace(record.getMessage(), "[redacted]")
        return text


def setup_logging() -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger("scaner")
    root.handlers = [handler]
    root.setLevel(logging.INFO)
    root.propagate = False
