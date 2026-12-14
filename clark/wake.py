"""Recognising the wake phrase "Hey Clark"."""
import re

# Speech recognition often hears "Clark" as clerk / clock / klark, so those count after "hey".
_WAKE = re.compile(
    r"^\W*(?:(?:hey|hi|hay|hello|ok|okay)[\s,.!-]*(?:clark|clarke|clerk|klark|clack|clock)"
    r"|clarke?|(?:हे|हेलो|हाय)\s*क्लार्क)(?![\w])[\s,.!?:-]*", re.IGNORECASE)


def split_wake(text: str) -> tuple[bool, str]:
    """Returns (was Clark called, the rest of the sentence)."""
    match = _WAKE.match(text or "")
    if not match:
        return False, (text or "").strip()
    return True, text[match.end():].strip()
