"""Turns a model's markdown into plain, readable text (no #, *, $, backticks or tables)."""
from __future__ import annotations

import re

_MONEY = re.compile(r"\$\s?(?=\d)")


def plain(text: str) -> str:
    if not text:
        return ""
    text = text.replace("\r\n", "\n")
    text = re.sub(r"```[^\n]*\n?", "", text)                       # code fences
    text = _MONEY.sub("USD ", text)                                # $5 -> USD 5 (money, not maths)
    text = re.sub(r"\$\$(.+?)\$\$", r"\1", text, flags=re.S)       # $$maths$$
    text = re.sub(r"\$([^$\n]+)\$", r"\1", text)                   # $maths$
    text = re.sub(r"\\\(|\\\)|\\\[|\\\]", "", text)                # \( \) \[ \]
    text = re.sub(r"\\(times|cdot)\b", "x", text)
    text = re.sub(r"\\(approx)\b", "about", text)
    text = re.sub(r"\\frac\{([^{}]*)\}\{([^{}]*)\}", r"\1/\2", text)
    text = re.sub(r"\\text\{([^{}]*)\}", r"\1", text)
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)          # images
    text = re.sub(r"\[([^\]]+)\]\((?:https?://)[^)]*\)", r"\1", text)  # links keep their words
    lines = []
    for line in text.split("\n"):
        stripped = line.strip()
        if re.fullmatch(r"[-*_=]{3,}", stripped) or re.fullmatch(r"\|?[\s:|-]{3,}\|?", stripped) and "|" in stripped:
            continue                                               # rules and table dividers
        if stripped.startswith("|") and stripped.endswith("|") and stripped.count("|") >= 2:
            line = ", ".join(c.strip() for c in stripped.strip("|").split("|") if c.strip())
        line = re.sub(r"^\s{0,3}#{1,6}\s*", "", line)              # headings
        line = re.sub(r"^\s*>\s?", "", line)                       # quotes
        line = re.sub(r"^(\s*)[*+•]\s+", r"\1- ", line)            # bullets -> simple hyphen lists
        lines.append(line.rstrip())
    text = "\n".join(lines)
    text = re.sub(r"\*\*(.+?)\*\*|__(.+?)__", lambda m: m.group(1) or m.group(2), text, flags=re.S)
    text = re.sub(r"(?<![\w*])\*(?!\s)([^*\n]+?)(?<!\s)\*(?!\w)", r"\1", text)
    text = re.sub(r"(?<![\w_])_(?!\s)([^_\n]+?)(?<!\s)_(?![\w_])", r"\1", text)
    text = text.replace("~~", "").replace("`", "")
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"[*$#]", "", text) if re.search(r"[*$#]\s|\s[*$#]|^[*$#]", text) else text
    return re.sub(r"\n{3,}", "\n\n", text).strip()
