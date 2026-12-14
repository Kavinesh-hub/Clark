"""Obeying "open ..." commands and locking the computer.

Only the sites and apps listed here (or added by the user in data/apps.json) can be
launched. Clark never runs commands written by the AI model.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import urllib.parse
import webbrowser
from pathlib import Path

# name: (home page, search page)
SITES = {
    "youtube": ("https://www.youtube.com", "https://www.youtube.com/results?search_query={q}"),
    "instagram": ("https://www.instagram.com", "https://www.instagram.com/explore/search/keyword/?q={q}"),
    "google": ("https://www.google.com", "https://www.google.com/search?q={q}"),
    "gmail": ("https://mail.google.com", "https://mail.google.com/mail/u/0/#search/{q}"),
    "whatsapp": ("https://web.whatsapp.com", None),
    "telegram": ("https://web.telegram.org", None),
    "facebook": ("https://www.facebook.com", "https://www.facebook.com/search/top?q={q}"),
    "twitter": ("https://x.com", "https://x.com/search?q={q}"),
    "linkedin": ("https://www.linkedin.com", "https://www.linkedin.com/search/results/all/?keywords={q}"),
    "spotify": ("https://open.spotify.com", "https://open.spotify.com/search/{q}"),
    "netflix": ("https://www.netflix.com", "https://www.netflix.com/search?q={q}"),
    "hotstar": ("https://www.hotstar.com", None),
    "amazon": ("https://www.amazon.in", "https://www.amazon.in/s?k={q}"),
    "flipkart": ("https://www.flipkart.com", "https://www.flipkart.com/search?q={q}"),
    "google maps": ("https://www.google.com/maps", "https://www.google.com/maps/search/{q}"),
    "google drive": ("https://drive.google.com", "https://drive.google.com/drive/search?q={q}"),
    "google calendar": ("https://calendar.google.com", None),
    "github": ("https://github.com", "https://github.com/search?q={q}"),
    "tradingview": ("https://www.tradingview.com", None),
    "moneycontrol": ("https://www.moneycontrol.com", None),
    "zerodha": ("https://kite.zerodha.com", None),
    "groww": ("https://groww.in", None),
    "nse": ("https://www.nseindia.com", None),
    "claude": ("https://claude.ai", None),
}
ALIASES = {"yt": "youtube", "you tube": "youtube", "insta": "instagram", "whats app": "whatsapp",
           "x": "twitter", "maps": "google maps", "drive": "google drive",
           "calendar": "google calendar", "mail": "gmail", "kite": "zerodha"}
APPS = {
    "win32": {
        "notepad": "notepad.exe", "calculator": "calc.exe", "paint": "mspaint.exe",
        "file explorer": "explorer.exe", "task manager": "taskmgr.exe", "settings": "ms-settings:",
        "camera": "microsoft.windows.camera:", "chrome": "chrome.exe", "edge": "msedge.exe",
        "word": "winword.exe", "excel": "excel.exe", "powerpoint": "powerpnt.exe", "vs code": "code",
    },
    "darwin": {
        "notepad": "TextEdit", "calculator": "Calculator", "file explorer": "Finder",
        "settings": "System Settings", "camera": "Photo Booth", "chrome": "Google Chrome",
        "safari": "Safari", "word": "Microsoft Word", "excel": "Microsoft Excel",
        "powerpoint": "Microsoft PowerPoint", "vs code": "Visual Studio Code", "notes": "Notes",
    },
    "linux": {
        "notepad": "gedit gnome-text-editor kate mousepad", "calculator": "gnome-calculator kcalc",
        "file explorer": "nautilus dolphin thunar", "settings": "gnome-control-center systemsettings",
        "chrome": "google-chrome chromium chromium-browser", "vs code": "code",
    },
}
APP_ALIASES = {"calc": "calculator", "explorer": "file explorer", "files": "file explorer",
               "my files": "file explorer", "finder": "file explorer", "vscode": "vs code",
               "visual studio code": "vs code", "google chrome": "chrome", "ms word": "word",
               "microsoft word": "word", "microsoft excel": "excel"}


class LaunchError(Exception):
    pass


class Computer:
    def __init__(self, custom_apps: Path | None = None, platform: str = sys.platform,
                 browser=None, launcher=None, runner=None):
        self.custom_apps = custom_apps
        self.platform = platform if platform in ("win32", "darwin") else "linux"
        self.browser = browser or webbrowser.open
        self.launcher = launcher or self._launch
        self.runner = runner or subprocess.run

    def _custom(self) -> dict:
        if not self.custom_apps or not self.custom_apps.exists():
            return {}
        try:
            data = json.loads(self.custom_apps.read_text(encoding="utf-8-sig"))
            return {str(k).lower(): str(v) for k, v in data.items()}
        except (ValueError, AttributeError):
            raise LaunchError("data/apps.json is not valid JSON.") from None

    def _launch(self, target: str) -> None:
        quiet = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
        if self.platform == "win32":
            os.startfile(shutil.which(target) or target)  # type: ignore[attr-defined]
        elif self.platform == "darwin":
            subprocess.run(["open", "-a", target], check=True, **quiet)
        else:
            program = next((p for p in map(shutil.which, [target, *target.split()]) if p), None)
            if not program:
                raise OSError("not installed")
            subprocess.Popen([program], **quiet)

    @staticmethod
    def clean(name: str) -> str:
        text = re.sub(r"^(please\s+)?(open|launch|start)\s+", "", (name or "").strip().lower())
        return re.sub(r"\s+(app|website|site|please)$", "", text).strip(" .!?")

    def is_known(self, name: str) -> bool:
        key = self.clean(name)
        return (ALIASES.get(key, key) in SITES or APP_ALIASES.get(key, key) in APPS[self.platform]
                or key in self._custom())

    def _web(self, url: str) -> None:
        if not self.browser(url):
            raise LaunchError("No web browser could be opened.")

    def open(self, name: str, search: str | None = None) -> dict:
        key = self.clean(name)
        if not key:
            raise LaunchError("What should I open?")
        site_key, app_key = ALIASES.get(key, key), APP_ALIASES.get(key, key)
        custom = self._custom()
        app = custom.get(key) or custom.get(app_key) or APPS[self.platform].get(app_key)
        if app:
            try:
                self.launcher(app)
                return {"opened": app_key, "kind": "app"}
            except (OSError, subprocess.SubprocessError):
                if site_key not in SITES:
                    raise LaunchError(f"I couldn't start {app_key}. Is it installed?") from None
        if site_key in SITES:
            home, finder = SITES[site_key]
            if search and finder:
                url = finder.format(q=urllib.parse.quote(search, safe=""))
            else:
                url = home
            self._web(url)
            note = "" if finder or not search else " This site has no search link, so I opened it."
            return {"opened": site_key, "url": url, "kind": "website", "note": note.strip()}
        raw = (name or "").strip()
        looks_like_site = re.fullmatch(r"(https?://\S+)|([\w-]+\.)+[a-z]{2,}(/\S*)?", raw, re.I)
        if looks_like_site:
            url = raw if raw.lower().startswith(("http://", "https://")) else "https://" + raw
            self._web(url)
            return {"opened": url, "kind": "website"}
        words = f"{key} {search}" if search else key
        url = SITES["google"][1].format(q=urllib.parse.quote(words, safe=""))
        self._web(url)
        return {"opened": "google search", "url": url, "kind": "search",
                "note": f"I don't know an app called {key}, so I searched Google for it."}

    def whatsapp(self, phone: str, text: str, send: bool = False) -> dict:
        """Opens the person's WhatsApp chat with the message typed in; on Windows it can press Enter."""
        from .messaging import whatsapp_links
        links = whatsapp_links(phone, text)
        used_app = False
        if self.platform == "win32":
            try:
                self.launcher(links["app"])
                used_app = True
            except (OSError, subprocess.SubprocessError):
                self._web(links["web"])
        else:
            self._web(links["web"])
        if not send:
            return {"opened_chat": True, "needs_tap": "The message is typed in. Press Enter in WhatsApp to send it."}
        if self.platform != "win32":
            return {"opened_chat": True, "needs_tap": "I can't press keys on this system, so press Enter in "
                                                       "WhatsApp to send it."}
        self.press_enter_when_ready(used_app)
        return {"opened_chat": True, "pressed_enter": True,
                "note": "I pressed Enter after the chat loaded. Look at WhatsApp to confirm it went."}

    def press_enter_when_ready(self, app_window: bool) -> None:
        """Waits for the chat window to load, brings it forward and presses Enter."""
        from .speech import NO_WINDOW, powershell
        script = ("Start-Sleep -Seconds " + ("6" if app_window else "12") + "\n"
                  "$w = New-Object -ComObject WScript.Shell\n"
                  "if ($w.AppActivate('WhatsApp')) { Start-Sleep -Milliseconds 800; $w.SendKeys('{ENTER}') }")
        try:
            subprocess.Popen(powershell(script), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
        except OSError:
            pass

    def lock(self) -> dict:
        if self.platform == "win32":
            import ctypes
            if not ctypes.windll.user32.LockWorkStation():  # type: ignore[attr-defined]
                raise LaunchError("Windows did not let me lock the screen.")
            return {"locked": True}
        if self.platform == "darwin":
            commands = [["osascript", "-e", 'tell application "System Events" to keystroke "q" '
                         "using {control down, command down}"], ["pmset", "displaysleepnow"]]
        else:
            commands = [["loginctl", "lock-session"], ["xdg-screensaver", "lock"]]
        for command in commands:
            try:
                if self.runner(command, capture_output=True, timeout=10).returncode == 0:
                    return {"locked": True}
            except (OSError, subprocess.SubprocessError):
                continue
        raise LaunchError("I couldn't lock this computer.")
