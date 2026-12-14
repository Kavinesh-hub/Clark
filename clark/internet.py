"""Internet access: reading web pages and news headlines (no extra packages)."""
from __future__ import annotations

import html
import html.parser
import http.client
import ipaddress
import json
import re
import socket
import ssl
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")
MAX_BYTES = 2_000_000


class WebError(Exception):
    pass


def http_get(url: str, timeout: float = 12, headers: dict | None = None) -> bytes:
    """Plain download used for the fixed market and news services."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read(MAX_BYTES * 4)
    except urllib.error.HTTPError as error:
        raise WebError(f"The service answered with error {error.code}.") from None
    except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as error:
        raise WebError(f"Could not connect: {getattr(error, 'reason', error)}") from None


def get_json(url: str) -> dict:
    try:
        return json.loads(http_get(url))
    except json.JSONDecodeError:
        raise WebError("The service sent an unreadable answer.") from None


# ---------- reading any page the user (or Clark) asks for ----------
def is_public_ip(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    return ip.is_global and not ip.is_multicast


def _check_peer(sock) -> None:
    # Checked on the live connection, so a changing DNS answer can't reach the home network.
    if not is_public_ip(sock.getpeername()[0]):
        sock.close()
        raise WebError("I only open public websites, not addresses on this computer or network.")


class _HTTPConnection(http.client.HTTPConnection):
    def connect(self):
        super().connect()
        _check_peer(self.sock)


class _HTTPSConnection(http.client.HTTPSConnection):
    def connect(self):
        super().connect()
        _check_peer(self.sock)


class _HTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_HTTPConnection, req)


class _HTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_HTTPSConnection, req, context=ssl.create_default_context())


class _Text(html.parser.HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "form", "iframe", "template"}
    BREAK = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "tr", "section", "article"}

    def __init__(self):
        super().__init__()
        self.parts, self.title, self._skip, self._in_title = [], "", 0, False

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip += 1
        elif tag == "title":
            self._in_title = True
        elif tag in self.BREAK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self._skip = max(0, self._skip - 1)
        elif tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self._skip:
            self.parts.append(data)


def html_to_text(markup: str) -> tuple[str, str]:
    parser = _Text()
    parser.feed(markup)
    lines = (" ".join(line.split()) for line in "".join(parser.parts).splitlines())
    return parser.title.strip(), "\n".join(line for line in lines if line)


def read_page(url: str, max_chars: int = 9000) -> dict:
    url = (url or "").strip()
    if "://" not in url:
        url = "https://" + url
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise WebError("That is not a web address.")
    try:
        found = socket.getaddrinfo(parts.hostname, None)
    except (socket.gaierror, UnicodeError):
        raise WebError(f"I can't find the website {parts.hostname}.") from None
    if not all(is_public_ip(item[4][0]) for item in found):
        raise WebError("I only open public websites, not addresses on this computer or network.")
    # No proxy, so the connection check above sees the real destination.
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), _HTTPHandler, _HTTPSHandler)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with opener.open(request, timeout=15) as response:
            kind = response.headers.get_content_type()
            charset = response.headers.get_content_charset() or "utf-8"
            raw = response.read(MAX_BYTES)
            final = response.geturl()
    except urllib.error.HTTPError as error:
        raise WebError(f"The website answered with error {error.code}.") from None
    except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as error:
        reason = getattr(error, "reason", error)
        if isinstance(reason, WebError):
            raise reason from None
        raise WebError(f"Could not open the page: {reason}") from None
    if not (kind.startswith("text/") or kind in ("application/json", "application/xml",
                                                 "application/xhtml+xml")):
        raise WebError(f"That address is a {kind} file, which I can't read as a page.")
    try:
        body = raw.decode(charset, errors="replace")
    except LookupError:
        body = raw.decode("utf-8", errors="replace")
    title, text = html_to_text(body) if "html" in kind else ("", body)
    return {"url": final, "title": title, "text": text[:max_chars],
            "truncated": len(text) > max_chars}


# ---------- news ----------
def parse_rss(data: bytes, limit: int = 8) -> list[dict]:
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        raise WebError("The news service sent an unreadable answer.") from None
    items = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        source = (item.findtext("source") or "").strip()
        if source and title.endswith(f" - {source}"):
            title = title[: -len(source) - 3]
        published = item.findtext("pubDate") or ""
        try:
            published = parsedate_to_datetime(published).astimezone().strftime("%d %b %H:%M")
        except (TypeError, ValueError):
            pass
        link = (item.findtext("link") or "").strip()
        if title:
            items.append({"title": title, "source": source, "published": published,
                          "link": link if link.startswith("https://") else ""})
        if len(items) >= limit:
            break
    return items


def news(topic: str = "Indian stock market", limit: int = 8) -> list[dict]:
    query = urllib.parse.urlencode(
        {"q": f"{topic} when:2d", "hl": "en-IN", "gl": "IN", "ceid": "IN:en"})
    return parse_rss(http_get(f"https://news.google.com/rss/search?{query}"), limit)


# ---------- searching the web (free, no key) ----------
_TAG = re.compile(r"<[^>]+>")
_ANCHOR = re.compile(r"<a\b([^>]*)>(.*?)</a>", re.S | re.I)


def _plain(markup: str) -> str:
    return " ".join(html.unescape(_TAG.sub("", markup)).split())


def parse_duckduckgo(page: str, limit: int = 6) -> list[dict]:
    results: list[dict] = []
    for attrs, inner in _ANCHOR.findall(page):
        if "result__a" in attrs:
            href = re.search(r'href="([^"]+)"', attrs)
            if not href:
                continue
            link = html.unescape(href.group(1))
            if link.startswith("//"):
                link = "https:" + link
            target = urllib.parse.parse_qs(urllib.parse.urlparse(link).query).get("uddg")
            if target:
                link = target[0]
            if link.startswith(("http://", "https://")):
                results.append({"title": _plain(inner), "url": link, "snippet": ""})
        elif "result__snippet" in attrs and results and not results[-1]["snippet"]:
            results[-1]["snippet"] = _plain(inner)
        if len(results) >= limit and results[-1]["snippet"]:
            break
    return results[:limit]


def parse_search_rss(data: bytes, limit: int = 6) -> list[dict]:
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        raise WebError("The search service sent an unreadable answer.") from None
    results = []
    for item in root.iter("item"):
        link = (item.findtext("link") or "").strip()
        if link.startswith(("http://", "https://")):
            results.append({"title": _plain(item.findtext("title") or ""), "url": link,
                            "snippet": _plain(item.findtext("description") or "")})
        if len(results) >= limit:
            break
    return results


def search(query: str, limit: int = 6) -> list[dict]:
    """Searches the web with free services and returns titles, links and short snippets."""
    query = (query or "").strip()[:300]
    if not query:
        raise WebError("What should I search for?")
    encoded = urllib.parse.quote_plus(query)
    attempts = (
        (f"https://html.duckduckgo.com/html/?q={encoded}", lambda raw: parse_duckduckgo(
            raw.decode("utf-8", "replace"), limit)),
        (f"https://www.bing.com/search?format=rss&q={encoded}", lambda raw: parse_search_rss(raw, limit)),
    )
    for url, parse in attempts:
        try:
            found = parse(http_get(url))
        except WebError:
            continue
        if found:
            return found
    raise WebError("I couldn't search the web just now. Check the internet connection.")
