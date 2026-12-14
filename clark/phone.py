"""Controlling an Android phone from Clark running inside Termux (with the Termux:API app).

Every action is a Termux:API command or an Android intent. Nothing here works on a computer.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import urllib.parse
from pathlib import Path

# Android package names of common apps.
PACKAGES = {
    "whatsapp": "com.whatsapp", "youtube": "com.google.android.youtube",
    "instagram": "com.instagram.android", "gmail": "com.google.android.gm",
    "chrome": "com.android.chrome", "maps": "com.google.android.apps.maps",
    "google maps": "com.google.android.apps.maps", "photos": "com.google.android.apps.photos",
    "play store": "com.android.vending", "telegram": "org.telegram.messenger",
    "facebook": "com.facebook.katana", "twitter": "com.twitter.android", "x": "com.twitter.android",
    "spotify": "com.spotify.music", "phonepe": "com.phonepe.app", "google pay": "com.google.android.apps.nbu.paisa.user",
    "gpay": "com.google.android.apps.nbu.paisa.user", "paytm": "net.one97.paytm",
    "camera": "com.android.camera", "calculator": "com.google.android.calculator",
    "clock": "com.google.android.deskclock", "contacts": "com.google.android.contacts",
    "messages": "com.google.android.apps.messaging", "phone": "com.google.android.dialer",
    "settings": "com.android.settings", "files": "com.google.android.apps.nbu.files",
    "snapchat": "com.snapchat.android", "linkedin": "com.linkedin.android",
    "netflix": "com.netflix.mediaclient", "zomato": "com.application.zomato",
    "swiggy": "in.swiggy.android", "amazon": "in.amazon.mShop.android.shopping",
    "flipkart": "com.flipkart.android", "uber": "com.ubercab", "ola": "com.olacabs.customer",
}
SETTINGS = {"wifi": "android.settings.WIFI_SETTINGS", "bluetooth": "android.settings.BLUETOOTH_SETTINGS",
            "settings": "android.settings.SETTINGS", "location": "android.settings.LOCATION_SOURCE_SETTINGS",
            "battery": "android.settings.BATTERY_SAVER_SETTINGS", "display": "android.settings.DISPLAY_SETTINGS",
            "sound": "android.settings.SOUND_SETTINGS", "airplane": "android.settings.AIRPLANE_MODE_SETTINGS"}


class PhoneError(ValueError):
    pass


class Phone:
    def __init__(self, runner=subprocess.run, which=shutil.which):
        self._run, self._which = runner, which

    # ---------- plumbing ----------
    @property
    def ready(self) -> bool:
        return bool(self._which("termux-battery-status"))

    def run(self, argv: list[str], timeout: int = 25, stdin: str | None = None) -> str:
        if not self._which(argv[0]):
            raise PhoneError(f"{argv[0]} is missing. In Termux run: pkg install termux-api, and install "
                             "the 'Termux:API' app from the same place you got Termux.")
        try:
            done = self._run(argv, capture_output=True, text=True, timeout=timeout, input=stdin)
        except subprocess.TimeoutExpired:
            raise PhoneError("The phone took too long to answer. Is the permission allowed?") from None
        except OSError as error:
            raise PhoneError(f"I couldn't run {argv[0]}: {error}") from None
        if done.returncode != 0:
            raise PhoneError((done.stderr or done.stdout or f"{argv[0]} failed").strip()[:300])
        return done.stdout or ""

    def json(self, argv: list[str], timeout: int = 25):
        text = self.run(argv, timeout).strip()
        try:
            return json.loads(text) if text else {}
        except ValueError:
            raise PhoneError("The phone gave an answer I couldn't read. Allow the permission and retry.") from None

    # ---------- apps and links ----------
    def open_app(self, name: str) -> dict:
        key = re.sub(r"^(open|launch|start)\s+", "", (name or "").strip().lower()).strip(" .")
        if key in SETTINGS:
            self.run(["am", "start", "-a", SETTINGS[key]])
            return {"opened": f"{key} settings"}
        package = PACKAGES.get(key) or (key if re.fullmatch(r"[a-z][\w]*(\.[\w]+)+", key) else None)
        if not package:
            raise PhoneError(f"I don't know the app '{name}'. Say its exact name, or give me its package "
                             "name, or I can search the web for it.")
        self.run(["am", "start", "-a", "android.intent.action.MAIN", "-c", "android.intent.category.LAUNCHER",
                  "-p", package])
        return {"opened": key or package}

    def open_url(self, url: str) -> dict:
        if not re.match(r"https?://", url or "", re.I):
            raise PhoneError("Only web addresses starting with http or https.")
        self.run(["termux-open-url", url])
        return {"opened": url}

    def whatsapp(self, phone: str, text: str) -> dict:
        """Opens the chat with the message typed in. Android lets the user tap Send."""
        url = f"whatsapp://send?phone={phone}&text={urllib.parse.quote(text or '', safe='')}"
        self.run(["am", "start", "-a", "android.intent.action.VIEW", "-d", url])
        return {"opened_chat": True, "needs_tap": "Tap the green send button in WhatsApp to send it."}

    # ---------- messages and calls ----------
    def sms(self, phone: str, text: str) -> dict:
        self.run(["termux-sms-send", "-n", phone, text])
        return {"sent_sms_to": phone}

    def call(self, phone: str) -> dict:
        self.run(["termux-telephony-call", phone])
        return {"calling": phone}

    def contacts(self) -> list[dict]:
        data = self.json(["termux-contact-list"], timeout=40)
        return [{"name": c.get("name", ""), "number": c.get("number", "")} for c in data if c.get("number")]

    # ---------- the phone itself ----------
    def battery(self) -> dict:
        return self.json(["termux-battery-status"])

    def location(self) -> dict:
        data = self.json(["termux-location", "-p", "network", "-r", "once"], timeout=40)
        return {k: data.get(k) for k in ("latitude", "longitude", "accuracy")}

    def torch(self, on: bool) -> dict:
        self.run(["termux-torch", "on" if on else "off"])
        return {"torch": "on" if on else "off"}

    def volume(self, level: int, stream: str = "music") -> dict:
        self.run(["termux-volume", stream, str(max(0, min(15, int(level))))])
        return {"volume": level, "stream": stream}

    def notify(self, title: str, text: str) -> dict:
        self.run(["termux-notification", "--title", title[:80], "--content", text[:400]])
        return {"notified": True}

    def clipboard(self, text: str | None = None) -> dict:
        if text is None:
            return {"clipboard": self.run(["termux-clipboard-get"]).strip()[:2000]}
        self.run(["termux-clipboard-set"], stdin=text)
        return {"copied": True}

    def photo(self, front: bool = False) -> tuple[bytes, str]:
        path = Path(tempfile.mkdtemp()) / "shot.jpg"
        self.run(["termux-camera-photo", "-c", "1" if front else "0", str(path)], timeout=40)
        if not path.exists():
            raise PhoneError("The camera didn't give a picture. Allow the camera for Termux:API.")
        return path.read_bytes(), "image/jpeg"

    def alarm(self, hour: int, minute: int, label: str = "") -> dict:
        if not (0 <= int(hour) <= 23 and 0 <= int(minute) <= 59):
            raise PhoneError("An alarm needs an hour from 0 to 23 and minutes from 0 to 59.")
        self.run(["am", "start", "-a", "android.intent.action.SET_ALARM", "--ei", "android.intent.extra.alarm.HOUR",
                  str(int(hour)), "--ei", "android.intent.extra.alarm.MINUTES", str(int(minute)),
                  "--es", "android.intent.extra.alarm.MESSAGE", label[:60] or "Clark"])
        return {"alarm_set": f"{int(hour):02d}:{int(minute):02d}"}

    def navigate(self, place: str) -> dict:
        self.run(["am", "start", "-a", "android.intent.action.VIEW", "-d",
                  "geo:0,0?q=" + urllib.parse.quote(place[:200], safe="")])
        return {"navigating_to": place}

    def speak(self, text: str) -> bool:
        try:
            subprocess.Popen(["termux-tts-speak", text[:1500]], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
            return True
        except OSError:
            return False

    def share_video(self, path: str, title: str = "", text: str = "") -> dict:
        raise PhoneError("Posting a video to YouTube needs the Clark Android app.")


def _needs_android_app(self, *args, **kwargs):
    raise PhoneError("This needs the Clark Android app (the Termux version can't do it).")


for _name in ("list_apps", "list_folder", "find_files", "read_file", "open_file", "screen_text", "screenshot",
              "tap", "type_text", "press", "scroll"):
    setattr(Phone, _name, _needs_android_app)
