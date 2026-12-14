"""Controlling a phone through the Clark Android app.

Clark runs on a server. The Android app (which shows Clark's page) keeps asking the server "anything
for me to do?", carries out each request on the phone (open an app, call, read contacts...) and sends
the answer back. The server's tools wait for that answer, so Clark can use what the phone says.
"""
from __future__ import annotations

import base64
import itertools
import queue
import threading
import time

from .phone import PACKAGES, SETTINGS, PhoneError

CONNECTED_FOR = 25.0        # the app counts as connected if it asked for work this recently


class DeviceHub:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self._requests: queue.Queue = queue.Queue()
        self._waiting: dict[str, dict] = {}
        self._ids = itertools.count(1)
        self._lock = threading.Lock()
        self.last_seen = -1e9

    @property
    def connected(self) -> bool:
        return self.clock() - self.last_seen < CONNECTED_FOR

    # ---- server side (a tool wants something done) ----
    def request(self, action: str, args: dict | None = None, timeout: float = 45.0):
        if not self.connected:
            raise PhoneError("The Clark app on the phone isn't connected right now. Open the Clark app "
                             "and keep it on screen.")
        request_id = str(next(self._ids))
        slot = {"event": threading.Event(), "result": None}
        with self._lock:
            self._waiting[request_id] = slot
        self._requests.put({"id": request_id, "action": action, "args": args or {}})
        try:
            if not slot["event"].wait(timeout):
                raise PhoneError("The phone didn't answer in time. If it asked for a permission, allow it "
                                 "and ask me again.")
        finally:
            with self._lock:
                self._waiting.pop(request_id, None)
        result = slot["result"]
        if not result["ok"]:
            raise PhoneError(str(result["data"] or "The phone couldn't do that.")[:300])
        return result["data"]

    # ---- app side (the phone's page asks for work and returns answers) ----
    def next_request(self, wait: float = 20.0) -> dict | None:
        self.last_seen = self.clock()
        try:
            return self._requests.get(timeout=wait)
        except queue.Empty:
            self.last_seen = self.clock()
            return None

    def deliver(self, request_id: str, ok: bool, data) -> bool:
        with self._lock:
            slot = self._waiting.get(str(request_id))
        if not slot:
            return False
        slot["result"] = {"ok": bool(ok), "data": data}
        slot["event"].set()
        return True


class RemotePhone:
    """Same methods as phone.Phone, carried out by the Clark Android app."""

    def __init__(self, hub: DeviceHub):
        self.hub = hub

    @property
    def ready(self) -> bool:
        return self.hub.connected

    def open_app(self, name: str) -> dict:
        import re
        key = re.sub(r"^(open|launch|start)\s+", "", (name or "").strip().lower()).strip(" .")
        if key in SETTINGS:
            self.hub.request("open_settings", {"page": SETTINGS[key]})
            return {"opened": f"{key} settings"}
        package = PACKAGES.get(key) or (key if re.fullmatch(r"[a-z][\w]*(\.[\w]+)+", key) else None)
        # the phone looks the name up among ALL its installed apps, so apps Clark has never heard of still open
        self.hub.request("open_app", {"package": package or "", "name": key})
        return {"opened": key or package}

    def open_url(self, url: str) -> dict:
        import re
        if not re.match(r"https?://", url or "", re.I):
            raise PhoneError("Only web addresses starting with http or https.")
        self.hub.request("open_url", {"url": url})
        return {"opened": url}

    def whatsapp(self, phone: str, text: str) -> dict:
        self.hub.request("whatsapp", {"phone": phone, "text": text})
        return {"opened_chat": True, "needs_tap": "Tap the green send button in WhatsApp to send it."}

    def sms(self, phone: str, text: str) -> dict:
        self.hub.request("sms", {"phone": phone, "text": text})
        return {"sent_sms_to": phone}

    def call(self, phone: str) -> dict:
        self.hub.request("call", {"phone": phone})
        return {"calling": phone}

    def contacts(self) -> list[dict]:
        data = self.hub.request("contacts")
        return [{"name": str(c.get("name", "")), "number": str(c.get("number", ""))}
                for c in (data or []) if c.get("number")]

    def battery(self) -> dict:
        return self.hub.request("battery")

    def location(self) -> dict:
        return self.hub.request("location")

    def torch(self, on: bool) -> dict:
        self.hub.request("torch", {"on": bool(on)})
        return {"torch": "on" if on else "off"}

    def volume(self, level: int, stream: str = "music") -> dict:
        level = max(0, min(15, int(level)))
        self.hub.request("volume", {"level": level})
        return {"volume": level, "stream": stream}

    def notify(self, title: str, text: str) -> dict:
        self.hub.request("notify", {"title": title[:80], "text": text[:400]})
        return {"notified": True}

    def clipboard(self, text: str | None = None) -> dict:
        if text is None:
            return {"clipboard": str(self.hub.request("clipboard_get") or "")[:2000]}
        self.hub.request("clipboard_set", {"text": text})
        return {"copied": True}

    def photo(self, front: bool = False) -> tuple[bytes, str]:
        data = self.hub.request("photo", {"front": bool(front)}, timeout=90.0)
        try:
            return base64.b64decode(data["base64"]), data.get("mime", "image/jpeg")
        except (KeyError, TypeError, ValueError):
            raise PhoneError("The camera didn't give a picture.") from None

    def alarm(self, hour: int, minute: int, label: str = "") -> dict:
        if not (0 <= int(hour) <= 23 and 0 <= int(minute) <= 59):
            raise PhoneError("An alarm needs an hour from 0 to 23 and minutes from 0 to 59.")
        self.hub.request("alarm", {"hour": int(hour), "minute": int(minute), "label": label[:60]})
        return {"alarm_set": f"{int(hour):02d}:{int(minute):02d}"}

    def navigate(self, place: str) -> dict:
        self.hub.request("navigate", {"place": place[:200]})
        return {"navigating_to": place}

    # ---- every app, files and folders, and the screen ----
    def list_apps(self) -> list[str]:
        return [str(x) for x in (self.hub.request("list_apps") or [])]

    def list_folder(self, path: str = "") -> dict:
        return self.hub.request("list_folder", {"path": path or ""}, timeout=30.0)

    def find_files(self, name: str, folder: str = "") -> list[dict]:
        return self.hub.request("find_files", {"name": name, "folder": folder or ""}, timeout=60.0) or []

    def read_file(self, path: str) -> dict:
        return self.hub.request("read_file", {"path": path}, timeout=60.0)

    def open_file(self, path: str) -> dict:
        """Opens a file in the app that handles it, or a folder in the Files app."""
        return {"opened": self.hub.request("open_file", {"path": path}, timeout=30.0)}

    def screen_text(self) -> list[dict]:
        return self.hub.request("screen_text") or []

    def screenshot(self) -> tuple[bytes, str]:
        data = self.hub.request("screenshot", timeout=30.0)
        try:
            return base64.b64decode(data["base64"]), data.get("mime", "image/jpeg")
        except (KeyError, TypeError, ValueError):
            raise PhoneError("The screenshot didn't come through.") from None

    def tap(self, text: str) -> str:
        return str(self.hub.request("tap", {"text": text}))

    def type_text(self, text: str, append: bool = False) -> str:
        return str(self.hub.request("type_text", {"text": text, "append": bool(append)}))

    def press(self, key: str) -> str:
        return str(self.hub.request("press", {"key": key}))

    def scroll(self, direction: str = "down") -> str:
        return str(self.hub.request("scroll", {"direction": direction}))

    def share_video(self, path: str, title: str = "", text: str = "") -> dict:
        """Opens a finished video in the YouTube app, ready for the person to tap Upload."""
        self.hub.request("share_video", {"url": path, "title": title[:100], "text": text[:2000]}, timeout=180.0)
        return {"opened_in_youtube": True,
                "next_step": "In YouTube, check the title and tap Upload. YouTube asks for that tap to publish."}

    def speak(self, text: str) -> bool:
        return False        # the page speaks replies itself
