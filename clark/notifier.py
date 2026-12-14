"""On the phone, reminders and market updates arrive as Android notifications and are spoken aloud."""
from __future__ import annotations

import logging
import threading

log = logging.getLogger("clark.notifier")


class PhoneNotifier:
    def __init__(self, app, pause: float = 5.0):
        self.app, self.pause = app, pause
        self.stopping = threading.Event()

    def deliver_one(self) -> bool:
        item = self.app.store.claim_notification("phone")
        if not item:
            return False
        try:
            self.app.phone.notify(item["title"], item["body"])
        except Exception as error:      # a missing permission must never stop the loop
            log.warning("notification failed: %s", error)
        if self.app.ui().get("voice", True):
            self.app.phone.speak(item["speech"])
        return True

    def _loop(self) -> None:
        while not self.stopping.is_set():
            try:
                busy = self.deliver_one()
            except Exception:
                log.exception("notifier failed")
                busy = False
            if not busy:
                self.stopping.wait(self.pause)

    def start(self) -> None:
        threading.Thread(target=self._loop, daemon=True).start()

    def stop(self) -> None:
        self.stopping.set()
