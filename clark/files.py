"""Access to the user's files, limited to approved folders.

Clark can list, search, read and open files, and save new notes. It never deletes,
renames or overwrites the user's files, and it will not touch keys or password files.
"""
from __future__ import annotations

import fnmatch
import os
import re
import subprocess
import sys
import time
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

PRIVATE_NAMES = [
    ".env", "*.env", ".env.*", "*.pem", "*.key", "*.pfx", "*.p12", "*.ppk", "*.kdbx",
    "*.keystore", "id_rsa*", "id_ed25519*", "wallet.dat", "*password*", "*passwd*",
    "*secret*", "*credential*", "*seed phrase*", "*seedphrase*", "*recovery code*",
    "*recovery-code*", "*backup code*", "*backup-code*", "*.ovpn",
]
SKIP_FOLDERS = {"node_modules", "__pycache__", "venv", ".venv", "appdata", "library", "$recycle.bin"}
TEXT_TYPES = {".txt", ".md", ".csv", ".tsv", ".log", ".json", ".xml", ".html", ".htm", ".css",
              ".js", ".ts", ".py", ".java", ".c", ".cpp", ".h", ".sql", ".yml", ".yaml",
              ".ini", ".toml", ".srt", ".rtf"}
# Only document and media files are opened, so nothing can be made to run.
OPENABLE = {".txt", ".md", ".csv", ".log", ".json", ".pdf", ".doc", ".docx", ".xls", ".xlsx",
            ".ppt", ".pptx", ".odt", ".ods", ".odp", ".rtf", ".jpg", ".jpeg", ".png", ".gif",
            ".bmp", ".webp", ".heic", ".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg",
            ".mp4", ".mkv", ".mov", ".avi", ".webm", ".epub"}
VISION_TYPES = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg",
                ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}


class FileError(Exception):
    pass


def is_private(name: str) -> bool:
    lowered = name.lower()
    return any(fnmatch.fnmatch(lowered, pattern) for pattern in PRIVATE_NAMES)


def system_open(path: Path) -> None:
    if sys.platform == "win32":
        os.startfile(str(path))  # type: ignore[attr-defined]
    else:
        tool = "open" if sys.platform == "darwin" else "xdg-open"
        subprocess.Popen([tool, str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _office_text(path: Path) -> str:
    """Text from Word, Excel and PowerPoint files using only the standard library."""
    kind = path.suffix.lower()
    local = lambda element: element.tag.rsplit("}", 1)[-1]
    with zipfile.ZipFile(path) as archive:
        if sum(i.file_size for i in archive.infolist() if i.filename.endswith(".xml")) > 40_000_000:
            raise FileError("That document is too large to read.")
        names = archive.namelist()
        xml = lambda name: ET.fromstring(archive.read(name))
        number = lambda name: int(re.search(r"(\d+)\.xml$", name)[1])
        out: list[str] = []
        if kind == ".docx":
            for para in xml("word/document.xml").iter():
                if local(para) == "p":
                    out.append("".join(t.text or "" for t in para.iter() if local(t) == "t"))
        elif kind == ".pptx":
            slides = [n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)]
            for slide in sorted(slides, key=number):
                out.append(f"[Slide {number(slide)}]")
                out += [t.text or "" for t in xml(slide).iter() if local(t) == "t"]
        else:
            shared = []
            if "xl/sharedStrings.xml" in names:
                for item in xml("xl/sharedStrings.xml"):
                    shared.append("".join(t.text or "" for t in item.iter() if local(t) == "t"))
            sheets = [n for n in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)]
            for sheet in sorted(sheets, key=number):
                out.append(f"[Sheet {number(sheet)}]")
                for row in (e for e in xml(sheet).iter() if local(e) == "row"):
                    cells = []
                    for cell in row:
                        text = "".join(t.text or "" for t in cell.iter() if local(t) in ("v", "t"))
                        if cell.get("t") == "s" and text.isdigit() and int(text) < len(shared):
                            text = shared[int(text)]
                        cells.append(text)
                    out.append("\t".join(cells))
    return "\n".join(line for line in out if line.strip())


class FileAccess:
    def __init__(self, folders: list[Path], notes_folder: Path | None = None, opener=system_open):
        self._folders = folders
        self._notes = notes_folder
        self.opener = opener

    @property
    def roots(self) -> list[Path]:
        return [f.resolve() for f in self._folders if f.is_dir()]

    def _inside(self, path: Path) -> Path | None:
        for root in self.roots:
            if path == root or root in path.parents:
                return root
        return None

    def check(self, raw: str) -> Path:
        """Return the real path if Clark is allowed to use it, else raise."""
        if not self.roots:
            raise FileError("No folders are shared with me. Set CLARK_FOLDERS in the .env file.")
        given = Path(str(raw).strip().strip('"')).expanduser()
        if not given.is_absolute():
            # Accept "Documents/report.docx" as well as a path inside a shared folder.
            options = [root.parent / given for root in self.roots] + [r / given for r in self.roots]
            given = next((p for p in options if p.exists() and self._inside(p.resolve())),
                         self.roots[0] / given)
        path = given.resolve()  # follows shortcuts/symlinks before checking
        root = self._inside(path)
        if root is None:
            raise FileError("That is outside the folders you shared with me.")
        below = path.relative_to(root).parts
        if any(p.startswith(".") or p.lower() in SKIP_FOLDERS for p in below) or any(
                is_private(p) for p in below):
            raise FileError("I don't open hidden, key or password files.")
        if not path.exists():
            raise FileError(f"I can't find {path.name}. Try searching for it first.")
        return path

    @staticmethod
    def _describe(path: Path) -> dict:
        info = path.stat()
        return {"name": path.name, "path": str(path),
                "type": "folder" if path.is_dir() else (path.suffix.lower().lstrip(".") or "file"),
                "size_kb": None if path.is_dir() else round(info.st_size / 1024, 1),
                "modified": datetime.fromtimestamp(info.st_mtime).strftime("%Y-%m-%d %H:%M")}

    def _visible(self, name: str) -> bool:
        return not (name.startswith(".") or name.startswith("~$")
                    or name.lower() in SKIP_FOLDERS or is_private(name))

    def list_folder(self, folder: str | None = None, limit: int = 80) -> dict:
        if not folder:
            return {"shared_folders": [str(r) for r in self.roots]}
        path = self.check(folder)
        if not path.is_dir():
            raise FileError(f"{path.name} is a file, not a folder.")
        entries = []
        for child in path.iterdir():
            if self._visible(child.name) and self._inside(child.resolve()):
                try:
                    entries.append(self._describe(child))
                except OSError:
                    continue
        entries.sort(key=lambda e: e["modified"], reverse=True)
        return {"folder": str(path), "total": len(entries), "items": entries[:limit]}

    def find(self, query: str, limit: int = 25, seconds: float = 8) -> dict:
        words = [w for w in re.split(r"\s+", (query or "").lower()) if w]
        if not words:
            raise FileError("What file name should I look for?")
        matches, deadline, complete = [], time.monotonic() + seconds, True
        seen: set[str] = set()
        for root in self.roots:
            for current, folders, names in os.walk(root):
                folders[:] = [f for f in folders if self._visible(f)]
                for name in folders + names:
                    if not (self._visible(name) and all(w in name.lower() for w in words)):
                        continue
                    path = Path(current) / name
                    try:
                        if str(path) not in seen and self._inside(path.resolve()):
                            seen.add(str(path))
                            matches.append(self._describe(path))
                    except OSError:
                        continue
                if time.monotonic() > deadline or len(matches) >= 500:
                    complete = False
                    break
            if not complete:
                break
        matches.sort(key=lambda e: e["modified"], reverse=True)
        return {"matches": matches[:limit], "found": len(matches), "searched_everything": complete}

    def read(self, raw: str, max_chars: int = 12000, start: int = 0) -> dict:
        path = self.check(raw)
        if path.is_dir():
            return self.list_folder(str(path))
        kind = path.suffix.lower()
        if path.stat().st_size > 25_000_000:
            raise FileError("That file is larger than 25 MB.")
        try:
            if kind in (".docx", ".xlsx", ".pptx"):
                text = _office_text(path)
            elif kind == ".pdf":
                try:
                    from pypdf import PdfReader
                except ImportError:
                    raise FileError("Use ask_about_file for this PDF.") from None
                text = "\n".join(page.extract_text() or "" for page in PdfReader(path).pages[:60])
                if not text.strip():
                    raise FileError("This PDF has no selectable text. Use ask_about_file.")
            elif kind in TEXT_TYPES or not kind:
                data = path.read_bytes()
                if b"\x00" in data[:4000] and data[:2] not in (b"\xff\xfe", b"\xfe\xff"):
                    raise FileError("That is not a text file.")
                text = data.decode("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff")
                                   else "utf-8-sig", errors="replace")
            elif kind in VISION_TYPES:
                raise FileError("Use ask_about_file to look at pictures.")
            else:
                raise FileError(f"I can't read {kind} files.")
        except FileError:
            raise
        except Exception as error:  # damaged or unusual documents
            raise FileError(f"I couldn't read {path.name}: {type(error).__name__}.") from None
        start = max(0, int(start))
        return {"path": str(path), "text": text[start:start + max_chars], "characters": len(text),
                "more_after": start + max_chars if len(text) > start + max_chars else None}

    def for_vision(self, raw: str) -> tuple[bytes, str, str]:
        path = self.check(raw)
        media = VISION_TYPES.get(path.suffix.lower())
        if not media:
            raise FileError("I can look at PDF, PNG, JPG, GIF and WEBP files this way.")
        limit = 20_000_000 if media == "application/pdf" else 5_000_000
        if path.stat().st_size > limit:
            raise FileError(f"That file is larger than {limit // 1_000_000} MB.")
        return path.read_bytes(), media, path.name

    def open(self, raw: str) -> dict:
        path = self.check(raw)
        if path.is_file() and path.suffix.lower() not in OPENABLE:
            raise FileError(f"For safety I don't open {path.suffix or 'that type of'} files.")
        try:
            self.opener(path)
        except OSError as error:
            raise FileError(f"Could not open it: {error}") from None
        return {"opened": str(path)}

    def save_note(self, title: str, text: str, append: bool = False) -> dict:
        folder = self._notes or ((self.roots[0] / "Clark Notes") if self.roots else None)
        if folder is None:
            raise FileError("There is no folder to save notes in.")
        folder.mkdir(parents=True, exist_ok=True)
        stem = re.sub(r"[^\w\- ]+", "", title or "").strip()[:60] or "note"
        path = folder / f"{stem}.md"
        if path.is_symlink():
            raise FileError("I won't write through a shortcut.")
        if append and path.exists():
            with path.open("a", encoding="utf-8") as handle:
                handle.write("\n" + text.rstrip() + "\n")
        else:
            counter = 2
            while path.exists():
                path = folder / f"{stem} ({counter}).md"
                counter += 1
            path.write_text(text.rstrip() + "\n", encoding="utf-8")
        return {"saved": str(path)}
