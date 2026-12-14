"""Background work: reminders, routine nudges, 5-hour market updates and video jobs."""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta

from .store import stamp

log = logging.getLogger("clark.scheduler")


class Scheduler:
    def __init__(self, app):
        self.app = app
        self.stopping = threading.Event()
        self._market = threading.Lock()

    def next_market_update(self) -> datetime | None:
        hours = self.app.settings.market_hours
        if not hours:
            return None
        last = self.app.store.get("market_last")
        if not last:
            return self.app.now()
        return datetime.fromisoformat(last) + timedelta(hours=hours)

    def market_update(self) -> dict | None:
        """Fetch, announce and record one market briefing."""
        if not self._market.acquire(blocking=False):
            return None
        try:
            now = self.app.now()
            self.app.store.set("market_last", stamp(now))
            try:
                result = self.app.markets.update()
            except Exception:
                hours = self.app.settings.market_hours or 5
                # try again in 15 minutes instead of waiting the whole interval
                self.app.store.set("market_last", stamp(
                    now - timedelta(hours=hours) + timedelta(minutes=15)))
                raise
            body = result["summary"] + ("\n" + result["analysis"] if result["analysis"] else "")
            self.app.store.notify("market", "Market update", body, result["spoken"], now)
            return result
        finally:
            self._market.release()

    def _market_in_background(self):
        try:
            self.market_update()
        except Exception as error:
            log.warning("market update failed: %s", error)

    def tick(self) -> None:
        self.app.planner.collect_due()
        due = self.next_market_update()
        if due and due <= self.app.now() and not self._market.locked():
            threading.Thread(target=self._market_in_background, daemon=True).start()

    def _loop(self, work, pause: float):
        while not self.stopping.is_set():
            try:
                busy = work()
            except Exception:
                log.exception("background task failed")
                busy = False
            if not busy:
                self.stopping.wait(pause)

    def start(self) -> None:
        self.app.studio.requeue_interrupted()
        for work, pause in ((lambda: self.tick(), 5), (self.app.studio.process_next, 3)):
            threading.Thread(target=self._loop, args=(work, pause), daemon=True).start()

    def stop(self) -> None:
        self.stopping.set()
