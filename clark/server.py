"""The dashboard server. On a computer it only listens on that computer; a hosted (cloud) install
listens publicly but demands the access code."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .config import ROOT
from .creations import CONTENT_TYPE
from .tools import KNOWN_ERRORS

log = logging.getLogger("clark.server")
WEB = ROOT / "web"
STATIC = {"/": ("index.html", "text/html"), "/style.css": ("style.css", "text/css"),
          "/app.js": ("app.js", "text/javascript"),
          "/ball.js": ("ball.js", "text/javascript"),
          "/viewer.js": ("viewer.js", "text/javascript"),
          "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
          "/sw.js": ("sw.js", "text/javascript"),
          "/icon-192.png": ("icon-192.png", "image/png"), "/icon-512.png": ("icon-512.png", "image/png")}
SESSION_DAYS = 30
CSP = ("default-src 'self'; script-src 'self' https://cdn.jsdelivr.net; "
       "style-src 'self' 'unsafe-inline'; img-src 'self' data:; media-src 'self' blob: mediastream:; "
       "connect-src 'self' https: wss: ws:; worker-src 'self' blob:; frame-ancestors 'none'")


def livekit_token(key: str, secret: str, room: str, identity: str, ttl: int = 3600) -> str:
    """A LiveKit access token (a standard HS256 JSON Web Token)."""
    def encode(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

    now = int(time.time())
    claims = {"iss": key, "sub": identity, "name": "Boss", "nbf": now - 30, "exp": now + ttl,
              "video": {"room": room, "roomJoin": True, "canPublish": True,
                        "canSubscribe": True, "canPublishData": True}}
    head = encode(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    body = f"{head}.{encode(json.dumps(claims).encode())}"
    signature = hmac.new(secret.encode(), body.encode(), hashlib.sha256).digest()
    return f"{body}.{encode(signature)}"


class Auth:
    """The access code for hosted installs: a signed cookie, with a brake on guessing."""

    def __init__(self, code: str, now=time.time):
        self.code, self.now = code, now
        self._key = hashlib.sha256(("clark-session|" + code).encode()).digest()
        self._fails: list[float] = []

    @property
    def required(self) -> bool:
        return bool(self.code)

    def _sign(self, expires: int) -> str:
        return hmac.new(self._key, str(expires).encode(), hashlib.sha256).hexdigest()

    def cookie_value(self) -> str:
        expires = int(self.now()) + SESSION_DAYS * 86400
        return f"{expires}.{self._sign(expires)}"

    def valid(self, cookie_header: str) -> bool:
        if not self.required:
            return True
        for part in (cookie_header or "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == "clark_auth":
                stamp, _, signature = value.partition(".")
                if stamp.isdigit() and int(stamp) > self.now() and hmac.compare_digest(
                        signature, self._sign(int(stamp))):
                    return True
        return False

    def try_login(self, attempt: str) -> bool:
        now = self.now()
        self._fails = [t for t in self._fails if now - t < 600]
        if len(self._fails) >= 5:
            raise ValueError("Too many wrong codes. Wait a few minutes and try again.")
        if hmac.compare_digest(hashlib.sha256(attempt.encode()).digest(),
                               hashlib.sha256(self.code.encode()).digest()):
            self._fails.clear()
            return True
        self._fails.append(now)
        return False


class Api:
    """One method per dashboard action."""

    def __init__(self, app, scheduler):
        self.app, self.scheduler = app, scheduler
        self._cache: tuple[float, dict] | None = None
        self.routes = [
            ("GET", r"/api/status", self.status),
            ("GET", r"/api/routines", self.routines),
            ("POST", r"/api/routines", self.add_routine),
            ("POST", r"/api/routines/(\d+)/done", self.mark_routine),
            ("DELETE", r"/api/routines/(\d+)", lambda q, b, i: app.planner.delete_routine(i)),
            ("GET", r"/api/reminders", lambda q, b: {"reminders": app.planner.reminders()}),
            ("POST", r"/api/reminders", self.add_reminder),
            ("DELETE", r"/api/reminders/(\d+)", lambda q, b, i: app.planner.delete_reminder(i)),
            ("GET", r"/api/markets", self.markets),
            ("GET", r"/api/markets/analyse", self.analyse),
            ("POST", r"/api/markets/watchlist", self.watchlist),
            ("POST", r"/api/markets/update", self.market_update),
            ("GET", r"/api/notifications", self.notifications),
            ("POST", r"/api/notifications/(\d+)/claim", self.claim),
            ("GET", r"/api/studio", lambda q, b: app.studio.overview()),
            ("POST", r"/api/studio/script", self.script),
            ("POST", r"/api/studio/video", self.video),
            ("GET", r"/api/studio/script/(\d+)", self.read_script),
            ("POST", r"/api/chat", lambda q, b: app.chat(str(b.get("message", "")))),
            ("POST", r"/api/chat/reset", self.reset),
            ("GET", r"/api/memories", lambda q, b: {"memories": app.memories()}),
            ("DELETE", r"/api/memories/(\d+)", self.forget),
            ("POST", r"/api/open", lambda q, b: app.open_app(str(b.get("name", "")))),
            ("POST", r"/api/lock", self.lock),
            ("GET", r"/api/contacts", lambda q, b: {"contacts": app.contacts.list()}),
            ("POST", r"/api/contacts", lambda q, b: app.contacts.save(
                str(b.get("name", "")), str(b.get("phone", "")), str(b.get("email", "")))),
            ("DELETE", r"/api/contacts/(\d+)", self.delete_contact),
            ("GET", r"/api/device/next", self.device_next),
            ("POST", r"/api/device/result", self.device_result),
            ("GET", r"/api/outbox", lambda q, b: {"sent": app.store.query(
                "SELECT at,kind,recipient,preview FROM outbox ORDER BY id DESC LIMIT 20")}),
            ("POST", r"/api/voice/token", self.token),
            ("GET", r"/api/diet", lambda q, b: app.diet.overview()),
            ("POST", r"/api/diet/profile", lambda q, b: app.diet.set_profile(b)),
            ("POST", r"/api/diet/estimate", lambda q, b: app.diet.estimate_text(str(b.get("text", "")))),
            ("POST", r"/api/diet/photo", self.food_photo),
            ("POST", r"/api/diet/log", self.log_meal),
            ("DELETE", r"/api/diet/meals/(\d+)", lambda q, b, i: app.diet.delete_meal(i)),
            ("POST", r"/api/diet/plan", lambda q, b: app.diet.plan(str(b.get("notes", "")))),
            ("GET", r"/api/ui", lambda q, b: app.ui()),
            ("POST", r"/api/ui", lambda q, b: app.set_ui(b)),
            ("GET", r"/api/settings", lambda q, b: app.key_status()),
            ("POST", r"/api/settings", self.save_keys),
        ]

    def device_next(self, query, body):
        """The Android app asks for work; this waits up to 20 seconds for some."""
        if not self.app.settings.phone_remote:
            raise ValueError("This Clark doesn't control a phone through the app.")
        request = self.app.device.next_request(20.0)
        return {"request": request}

    def device_result(self, query, body):
        if not self.app.settings.phone_remote:
            raise ValueError("This Clark doesn't control a phone through the app.")
        done = self.app.device.deliver(str(body.get("id", "")), bool(body.get("ok")), body.get("data"))
        return {"ok": done}

    def lock(self, query, body):
        if self.app.settings.mode != "desktop":
            raise ValueError("Locking works on the computer app only.")
        return self.app.computer.lock()

    def delete_contact(self, query, body, contact_id):
        self.app.store.execute("DELETE FROM contacts WHERE id=?", (int(contact_id),))
        return {"ok": True}

    def food_photo(self, query, body):
        from .diet import decode_photo
        data = decode_photo(str(body.get("image", "")))
        if body.get("log_and_plan"):
            return self.app.food_photo(data)
        return self.app.diet.estimate_photo(data)

    def log_meal(self, query, body):
        if body.get("last"):
            return self.app.diet.log_last()
        return self.app.diet.add_meal(body.get("name"), body.get("calories"), body.get("protein_g", 0),
                                      body.get("carbs_g", 0), body.get("fat_g", 0))

    def save_keys(self, query, body):
        allowed = ("GEMINI_API_KEY", "LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET",
                   "CLARK_VOICE_ID", "EMAIL_ADDRESS", "EMAIL_APP_PASSWORD", "SMTP_HOST")
        unknown = [k for k in body if k not in allowed]
        if unknown:
            raise ValueError("Unknown setting.")
        return self.app.save_keys(body)   # keys are never sent back to the page

    def status(self, query, body):
        s = self.app.settings
        due = self.scheduler.next_market_update()
        return {"brain": self.app.brain.available, "model": s.model, "mode": s.mode,
                "email": self.app.mailer.ready,
                "voice": s.livekit_ready, "wake_reply": s.wake_reply,
                "market_hours": s.market_hours,
                "next_market_update": due.isoformat(timespec="minutes") if due else None,
                "folders": [str(f) for f in self.app.files.roots]}

    def routines(self, query, body):
        p = self.app.planner
        return {"today": p.today(), "week": p.week(), "all": p.routines()}

    def add_routine(self, query, body):
        return self.app.planner.add_routine(str(body.get("name", "")), body.get("time") or None,
                                            body.get("days") or None)

    def mark_routine(self, query, body, routine_id):
        return self.app.planner.mark_routine(routine_id, bool(body.get("done", True)))

    def add_reminder(self, query, body):
        return self.app.planner.add_reminder(
            str(body.get("text", "")), body.get("at") or None, body.get("in_minutes"),
            body.get("repeat") or "none")

    def markets(self, query, body):
        fresh = query.get("refresh") == "1"
        if fresh or not self._cache or time.monotonic() - self._cache[0] > 120:
            m = self.app.markets
            self._cache = (time.monotonic(), {"overview": m.overview(), "watchlist": m.watched()})
        due = self.scheduler.next_market_update()
        return {**self._cache[1], "last": self.app.markets.last_update(),
                "next": due.isoformat(timespec="minutes") if due else None}

    def analyse(self, query, body):
        markets = self.app.markets
        data = markets.stock(markets.resolve(query.get("q", "")))
        opinion = ""
        if query.get("opinion") == "1" and self.app.brain.available:
            facts = {k: v for k, v in data.items() if k != "history"}
            opinion = self.app.brain.ask(
                "Analyse this stock in under 120 words: trend, momentum, key levels and risks. "
                "Use only these numbers. End with 'Information, not financial advice.'\n"
                + json.dumps(facts), effort="low")
        return {**data, "opinion": opinion}

    def watchlist(self, query, body):
        result = self.app.markets.change_watchlist(str(body.get("action")), str(body.get("stock", "")))
        self._cache = None
        return result

    def market_update(self, query, body):
        return self.scheduler.market_update() or {"summary": "An update is already running."}

    def notifications(self, query, body):
        after = query.get("after", "")
        if after.isdigit():
            rows = self.app.store.query(
                "SELECT * FROM notifications WHERE id>? ORDER BY id LIMIT 30", (int(after),))
        else:
            rows = self.app.store.query(
                "SELECT * FROM (SELECT * FROM notifications ORDER BY id DESC LIMIT 8) ORDER BY id")
        return {"notifications": rows}

    def claim(self, query, body, note_id):
        row = self.app.store.claim_notification("browser", notification_id=int(note_id))
        return {"claimed": row is not None}

    def script(self, query, body):
        if not self.app.brain.available:
            raise ValueError("Writing scripts needs the free Gemini key. Paste it under Settings.")
        return self.app.studio.write_script(
            str(body.get("topic", "")), body.get("seconds") or 45,
            str(body.get("platform") or "YouTube Shorts / Reels"),
            str(body.get("language") or "English"))

    def video(self, query, body):
        return self.app.studio.request_video(
            str(body.get("topic", "")), body.get("script_id"), str(body.get("text", "")),
            str(body.get("orientation", "vertical")), int(body.get("seconds") or 45),
            character=str(body.get("character") or ""), look=str(body.get("look") or ""))

    def read_script(self, query, body, script_id):
        from .studio import to_markdown
        script = self.app.studio.script(int(script_id))
        return {"script": script, "markdown": to_markdown(script)}

    def reset(self, query, body):
        self.app.history = []
        return {"ok": True}

    def forget(self, query, body, memory_id):
        self.app.store.execute("DELETE FROM memories WHERE id=?", (int(memory_id),))
        return {"ok": True}

    def token(self, query, body):
        s = self.app.settings
        if not s.livekit_ready:
            raise ValueError("The LiveKit keys are not set. Paste them under Settings.")
        room = f"clark-{'g-' if body.get('greeted') else ''}{secrets.token_hex(5)}"
        return {"url": s.livekit_url, "room": room,
                "token": livekit_token(s.livekit_key, s.livekit_secret, room, "boss")}


def make_server(app, scheduler, port: int | None = None) -> ThreadingHTTPServer:
    api = Api(app, scheduler)
    auth = Auth(app.settings.access_code)
    public_hosts = set(app.settings.public_hosts)
    if app.settings.host not in ("127.0.0.1", "localhost") and not auth.required:
        raise ValueError("A hosted Clark must have CLARK_ACCESS_CODE set, or anyone could use it.")
    # A hosted install may be reached under any address its host gives it, because every request
    # needs the signed login cookie anyway (and cookies are SameSite=Strict).
    allow_any_host = (auth.required and app.settings.host not in ("127.0.0.1", "localhost")
                      and not public_hosts)

    class Handler(BaseHTTPRequestHandler):
        server_version = "Clark"

        def log_message(self, *args):
            pass

        def _local(self) -> bool:
            # Refusing other host names stops websites from reaching Clark through DNS tricks.
            port_number = self.server.server_address[1]
            hosts = {f"127.0.0.1:{port_number}", f"localhost:{port_number}"}
            host = self.headers.get("Host", "").lower()
            if host not in hosts and not allow_any_host and host.split(":")[0] not in public_hosts:
                return False
            origin = self.headers.get("Origin")
            return origin is None or origin in {f"http://{host}", f"https://{host}"}

        def _secure(self) -> bool:
            return self.headers.get("X-Forwarded-Proto", "") == "https"

        def _headers(self, status, content_type, length, extra=None):
            self.send_response(status)
            for key, value in {"Content-Type": content_type, "Content-Length": str(length),
                               "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store",
                               "Content-Security-Policy": CSP, "Referrer-Policy": "no-referrer",
                               **(extra or {})}.items():
                self.send_header(key, value)
            self.end_headers()

        def _json(self, data, status=HTTPStatus.OK):
            payload = json.dumps(data, ensure_ascii=False, default=str).encode()
            self._headers(status, "application/json; charset=utf-8", len(payload))
            self.wfile.write(payload)

        def _creation(self, name: str):
            path = app.creations.file(name)
            if path is None:
                return self._json({"error": "Not found"}, 404)
            data = path.read_bytes()
            self._headers(200, CONTENT_TYPE[path.suffix[1:]], len(data), {"Content-Disposition": f'inline; filename="{name}"'})
            self.wfile.write(data)

        def _video(self, name: str):
            path = app.studio.folder / name
            if not re.fullmatch(r"video-\d+\.mp4", name) or not path.is_file():
                return self._json({"error": "Not found"}, 404)
            size = path.stat().st_size
            start, end, status = 0, size - 1, 200
            wanted = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
            if wanted and (wanted[1] or wanted[2]):
                if wanted[1]:
                    start = int(wanted[1])
                    end = min(int(wanted[2]), size - 1) if wanted[2] else size - 1
                else:
                    start = max(0, size - int(wanted[2]))
                if start > end:
                    self._headers(416, "video/mp4", 0, {"Content-Range": f"bytes */{size}"})
                    return
                status = 206
            extra = {"Accept-Ranges": "bytes"}
            if status == 206:
                extra["Content-Range"] = f"bytes {start}-{end}/{size}"
            self._headers(status, "video/mp4", end - start + 1, extra)
            with path.open("rb") as handle:
                handle.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = handle.read(min(262144, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)

        def _login(self):
            if self.headers.get("X-Clark") != "1":
                return self._json({"error": "Forbidden"}, 403)
            try:
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(min(length, 2000)) or b"{}")
                attempt = str(body.get("code", ""))
                ok = auth.try_login(attempt)
            except ValueError as error:
                return self._json({"error": str(error) if "Too many" in str(error) else "Bad request"}, 429)
            if not ok:
                return self._json({"error": "That code is not right."}, 401)
            flags = "; HttpOnly; SameSite=Strict; Path=/; Max-Age=" + str(SESSION_DAYS * 86400)
            if self._secure():
                flags += "; Secure"
            payload = json.dumps({"ok": True}).encode()
            self._headers(200, "application/json; charset=utf-8", len(payload),
                          {"Set-Cookie": f"clark_auth={auth.cookie_value()}{flags}"})
            self.wfile.write(payload)

        def _handle(self, method: str):
            if not self._local():
                return self._json({"error": "Forbidden"}, 403)
            parts = urllib.parse.urlsplit(self.path)
            query = {k: v[0] for k, v in urllib.parse.parse_qs(parts.query).items()}
            if method == "GET" and parts.path in STATIC:      # the page itself is public; its data is not
                name, kind = STATIC[parts.path]
                try:
                    data = (WEB / name).read_bytes()
                except OSError:
                    return self._json({"error": "Not found"}, 404)
                self._headers(200, kind if kind.startswith("image") else f"{kind}; charset=utf-8", len(data),
                              {"Cache-Control": "no-cache"})
                self.wfile.write(data)
                return
            if parts.path == "/api/auth" and method == "GET":
                return self._json({"required": auth.required, "ok": auth.valid(self.headers.get("Cookie", ""))})
            if parts.path == "/api/login" and method == "POST":
                return self._login()
            if not auth.valid(self.headers.get("Cookie", "")):
                return self._json({"error": "login"}, 401)
            if method == "GET" and parts.path.startswith("/creations/"):
                return self._creation(parts.path.removeprefix("/creations/"))
            if method == "GET" and parts.path.startswith("/videos/"):
                return self._video(parts.path.removeprefix("/videos/"))
            body = {}
            if method != "GET":
                # A custom header means other websites can't send this without permission.
                if self.headers.get("X-Clark") != "1":
                    return self._json({"error": "Forbidden"}, 403)
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                    if not 0 <= length <= (6_000_000 if parts.path in ("/api/diet/photo", "/api/device/result") else 200_000):
                        return self._json({"error": "Request too large"}, 413)
                    body = json.loads(self.rfile.read(length) or b"{}")
                    if not isinstance(body, dict):
                        raise ValueError
                except ValueError:
                    return self._json({"error": "Bad request"}, 400)
            for verb, pattern, action in api.routes:
                match = re.fullmatch(pattern, parts.path)
                if verb == method and match:
                    try:
                        return self._json(action(query, body, *match.groups()))
                    except KNOWN_ERRORS + (TypeError,) as error:
                        return self._json({"error": str(error)}, 400)
                    except Exception as error:
                        log.exception("request failed: %s", parts.path)
                        return self._json({"error": f"{type(error).__name__}: {error}"}, 500)
            self._json({"error": "Not found"}, 404)

        def _safe(self, method):
            try:
                self._handle(method)
            except (BrokenPipeError, ConnectionError):
                pass  # the browser closed the page

        def do_GET(self):
            self._safe("GET")

        def do_POST(self):
            self._safe("POST")

        def do_DELETE(self):
            self._safe("DELETE")

    server = ThreadingHTTPServer((app.settings.host, app.settings.port if port is None else port), Handler)
    server.daemon_threads = True
    return server
