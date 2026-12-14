"""Looking at the screen: one picture of the whole desktop, shrunk before it goes to Gemini."""
from __future__ import annotations

import io

MAX_SIDE = 1600


class ScreenError(ValueError):
    pass


def capture(grab=None) -> tuple[bytes, str]:
    """(JPEG bytes, media type) of everything on screen right now (Windows or macOS)."""
    try:
        from PIL import Image, ImageGrab
    except ImportError:
        raise ScreenError("Looking at the screen needs Pillow. Run setup again.") from None
    try:
        picture = (grab or (lambda: ImageGrab.grab(all_screens=True)))()
    except Exception as error:   # no display, permission denied, a locked screen...
        raise ScreenError(f"I couldn't see the screen right now ({type(error).__name__}). "
                          "Is the computer locked?") from None
    picture = picture.convert("RGB")
    scale = min(1.0, MAX_SIDE / max(picture.size))
    if scale < 1:
        picture = picture.resize((round(picture.width * scale), round(picture.height * scale)), Image.LANCZOS)
    out = io.BytesIO()
    picture.save(out, "JPEG", quality=82)
    return out.getvalue(), "image/jpeg"
