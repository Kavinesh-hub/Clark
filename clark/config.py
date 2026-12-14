"""Settings, read from the .env file in the project folder (no extra packages needed)."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_env(path: Path | None = None) -> None:
    path = path or ROOT / ".env"
    if not path.exists():
        return
    # utf-8-sig copes with the marker Windows Notepad sometimes adds.
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = (part.strip() for part in line.split("=", 1))
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        else:
            value = value.split(" #", 1)[0].strip()
        if value:
            os.environ.setdefault(key, value)


def _phone_folders() -> list[Path]:
    """Android (Termux): the phone's own shared storage, once `termux-setup-storage` was run."""
    base = Path.home() / "storage" / "shared"
    names = ["DCIM", "Download", "Documents", "Pictures", "Movies", "Music"]
    return [base / n for n in names if (base / n).is_dir()]


def _default_folders() -> list[Path]:
    home = Path.home()
    names = ["Desktop", "Documents", "Downloads", "Pictures"]
    # Windows often moves these into OneDrive.
    candidates = [home / n for n in names] + [home / "OneDrive" / n for n in names]
    return [p for p in candidates if p.is_dir()]


class Settings:
    """Values are read when used, so changing the environment takes effect."""

    def __init__(self, **overrides):
        self._overrides = overrides

    def _get(self, key: str, default: str = "") -> str:
        if key in self._overrides:
            return self._overrides[key]
        return os.getenv(key, "") or default

    @property
    def mode(self) -> str:
        """desktop: this Windows/Mac computer. phone: Clark runs inside Termux on an Android phone
        and controls it. cloud: Clark is hosted for a phone browser and touches no device."""
        wanted = self._get("CLARK_MODE").lower()
        if wanted in ("desktop", "phone", "cloud"):
            return wanted
        if os.getenv("TERMUX_VERSION") or "com.termux" in os.getenv("PREFIX", ""):
            return "phone"
        return "desktop"

    @property
    def phone_remote(self) -> bool:
        """True when a hosted Clark controls the phone through the Clark Android app."""
        return self._get("CLARK_PHONE").lower() == "remote"

    @property
    def host(self) -> str:
        return self._get("CLARK_HOST", "127.0.0.1")

    @property
    def public_hosts(self) -> list[str]:
        """Extra host names the server answers to (the hosted address of a cloud install)."""
        return [h.strip().lower() for h in self._get("CLARK_PUBLIC_HOSTS").split(",") if h.strip()]

    @property
    def access_code(self) -> str:
        return self._get("CLARK_ACCESS_CODE")

    @property
    def email_address(self) -> str:
        return self._get("EMAIL_ADDRESS")

    @property
    def email_password(self) -> str:
        return self._get("EMAIL_APP_PASSWORD")

    @property
    def smtp_host(self) -> str:
        return self._get("SMTP_HOST", "smtp.gmail.com")

    @property
    def smtp_port(self) -> int:
        try:
            return int(self._get("SMTP_PORT", "465"))
        except ValueError:
            return 465

    @property
    def default_country(self) -> str:
        return self._get("CLARK_COUNTRY_CODE", "91")

    @property
    def gemini_key(self) -> str:
        return self._get("GEMINI_API_KEY") or self._get("GOOGLE_API_KEY")

    @property
    def image_model(self) -> str:
        return self._get("CLARK_IMAGE_MODEL") or "gemini-2.5-flash-image"

    @property
    def gemini_url(self) -> str:
        return self._get("GEMINI_BASE_URL", "https://generativelanguage.googleapis.com").rstrip("/")

    @property
    def model(self) -> str:
        # A current free-tier model. CLARK_MODEL can name another one.
        return self._get("CLARK_MODEL", "gemini-3.8-flash")

    @property
    def fallback_models(self) -> list[str]:
        raw = self._get("CLARK_FALLBACK_MODELS", "gemini-3.5-flash-lite,gemini-3.1-flash-lite")
        return [m.strip() for m in raw.split(",") if m.strip()]

    @property
    def effort(self) -> str:
        """How hard the model thinks before answering: minimal, low, medium or high."""
        return self._get("CLARK_EFFORT", "medium")

    @property
    def voice_model(self) -> str:
        return self._get("CLARK_VOICE_MODEL", self.model)

    @property
    def voice_effort(self) -> str:
        return self._get("CLARK_VOICE_EFFORT", "low")

    @property
    def voice_id(self) -> str:
        # "Blake", an adult male voice from LiveKit's suggested list.
        return self._get("CLARK_VOICE_ID", "a167e0f3-df7e-4d52-a9c3-f949145efdab")

    @property
    def stt_language(self) -> str:
        return self._get("CLARK_STT_LANGUAGE", "multi")

    @property
    def tts_language(self) -> str:
        return self._get("CLARK_TTS_LANGUAGE", "en")

    @property
    def wake_reply(self) -> str:
        return self._get("CLARK_WAKE_REPLY", "Yes boss, how can I help you?")

    @property
    def port(self) -> int:
        try:
            return int(self._get("CLARK_PORT") or self._get("PORT", "8765"))   # PORT: set by web hosts
        except ValueError:
            return 8765

    @property
    def data_dir(self) -> Path:
        return Path(self._get("CLARK_DATA_DIR", str(ROOT / "data"))).expanduser()

    @property
    def folders(self) -> list[Path]:
        """Folders Clark may read. Separate several with ; in CLARK_FOLDERS."""
        if self.mode == "cloud":
            return []                                  # a hosted Clark never touches files
        raw = self._get("CLARK_FOLDERS")
        if not raw:
            return _phone_folders() if self.mode == "phone" else _default_folders()
        return [Path(p.strip()).expanduser() for p in raw.split(";") if p.strip()]

    @property
    def market_hours(self) -> float:
        try:
            return max(0.0, float(self._get("MARKET_UPDATE_HOURS", "5")))
        except ValueError:
            return 5.0

    @property
    def watchlist_default(self) -> list[str]:
        raw = self._get("CLARK_WATCHLIST", "RELIANCE.NS,TCS.NS,HDFCBANK.NS,INFY.NS")
        return [s.strip().upper() for s in raw.split(",") if s.strip()]

    @property
    def livekit_url(self) -> str:
        return self._get("LIVEKIT_URL")

    @property
    def livekit_key(self) -> str:
        return self._get("LIVEKIT_API_KEY")

    @property
    def livekit_secret(self) -> str:
        return self._get("LIVEKIT_API_SECRET")

    @property
    def livekit_ready(self) -> bool:
        return bool(self.livekit_url and self.livekit_key and self.livekit_secret)


# Keys that the Settings window and dashboard may write to .env.
EDITABLE = ("GEMINI_API_KEY", "LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET", "CLARK_VOICE_ID",
            "EMAIL_ADDRESS", "EMAIL_APP_PASSWORD", "SMTP_HOST")


def save_env(updates: dict[str, str], path: Path | None = None) -> None:
    """Writes values into .env (creating it) and applies them straight away."""
    path = path or ROOT / ".env"
    clean = {}
    for key, value in updates.items():
        if key not in EDITABLE:
            raise ValueError(f"{key} can't be changed here.")
        value = (value or "").strip()
        if "\n" in value or "\r" in value or len(value) > 500:
            raise ValueError("That value doesn't look right.")
        clean[key] = value
    lines = path.read_text(encoding="utf-8-sig").splitlines() if path.exists() else []
    done = set()
    for number, line in enumerate(lines):
        key = line.split("=", 1)[0].strip().lstrip("#").strip()
        if key in clean and (line.strip().startswith(key) or line.strip().startswith("#")):
            if key in done:
                continue
            lines[number] = f"{key}={clean[key]}"
            done.add(key)
    for key, value in clean.items():
        if key not in done:
            lines.append(f"{key}={value}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    for key, value in clean.items():
        if value:
            os.environ[key] = value
        else:
            os.environ.pop(key, None)
