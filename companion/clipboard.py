"""Controlled clipboard fallback with best-effort clearing."""
import threading


class ClipboardGuard:
    def __init__(self, backend):
        self.backend = backend  # get_text()/set_text(value)

    def copy_with_clear(self, value: str, clear_after_seconds: float = 30):
        previous = self.backend.get_text()
        self.backend.set_text(value)

        def clear():
            # Only clear if our value is still present; never destroy
            # unrelated clipboard content the user copied afterwards.
            if self.backend.get_text() == value:
                self.backend.set_text(previous or "")

        timer = threading.Timer(clear_after_seconds, clear)
        timer.daemon = True
        timer.start()
        return timer
