"""Turns a script into an MP4: animated blue scenes, captions and a voice-over.

Needs Pillow and imageio-ffmpeg. The voice-over uses the speech engine that is
already part of the operating system (Windows, macOS, or espeak on Linux).
"""
from __future__ import annotations

import io
import math
import os
import shutil
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

from array import array

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import scenery
from .ball import EyeMotion, eye_polygons, hex_ball

FPS = 20
RATE = 22050
SIZES = {"vertical": (720, 1280), "landscape": (1280, 720), "square": (1080, 1080)}
WHITE, CYAN, DIM = (244, 249, 255), (92, 214, 255), (150, 178, 214)

WINDOWS_SPEECH_MANY = """
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$genders = @($env:CLARK_GENDERS -split ',')
$n = 0
foreach ($txt in (Get-ChildItem -LiteralPath $env:CLARK_DIR -Filter 'scene*.txt' | Sort-Object Name)) {
  $g = if ($n -lt $genders.Count -and $genders[$n] -eq 'female') { [System.Speech.Synthesis.VoiceGender]::Female } else { [System.Speech.Synthesis.VoiceGender]::Male }
  try { $s.SelectVoiceByHints($g) } catch {}
  $n++
  $s.SetOutputToWaveFile([System.IO.Path]::ChangeExtension($txt.FullName, '.wav'))
  $s.Speak([System.IO.File]::ReadAllText($txt.FullName, [System.Text.Encoding]::UTF8))
}
$s.Dispose()
"""

WINDOWS_SPEECH = """
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$g = if ($env:CLARK_GENDER -eq 'female') { [System.Speech.Synthesis.VoiceGender]::Female } else { [System.Speech.Synthesis.VoiceGender]::Male }
try { $s.SelectVoiceByHints($g) } catch {}
$s.SetOutputToWaveFile($env:CLARK_WAV)
$s.Speak([System.IO.File]::ReadAllText($env:CLARK_TXT, [System.Text.Encoding]::UTF8))
$s.Dispose()
"""


def ffmpeg_path() -> str:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        found = shutil.which("ffmpeg")
        if not found:
            raise RuntimeError("ffmpeg is missing. Run: pip install imageio-ffmpeg") from None
        return found


def system_speech(text: str, wav: Path, gender: str = "male") -> bool:
    """Speak text into a sound file. Text travels in a file, never in a command."""
    source = wav.with_suffix(".txt")
    source.write_text(text, encoding="utf-8")
    environment = {**os.environ, "CLARK_TXT": str(source), "CLARK_WAV": str(wav), "CLARK_GENDER": gender}
    if sys.platform == "win32":
        command = ["powershell", "-NoProfile", "-NonInteractive", "-Command", WINDOWS_SPEECH]
    elif sys.platform == "darwin":
        command = ["say", "-v", "Samantha" if gender == "female" else "Alex", "-o", str(wav),
                   "--data-format=LEI16@22050", "-f", str(source)]
    else:
        engine = shutil.which("espeak-ng") or shutil.which("espeak")
        if not engine:
            return False
        voice = "en-us+f3" if gender == "female" else "en-us+m3"
        command = [engine, "-v", voice, "-s", "150", "-g", "3", "-w", str(wav), "-f", str(source)]
    try:
        subprocess.run(command, env=environment, check=True, capture_output=True, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return False
    return wav.exists() and wav.stat().st_size > 200


def _fade(sound: bytes, milliseconds: int = 12) -> bytes:
    """Softens the first and last instants of a voice clip so scene joins do not click or crackle."""
    if len(sound) < 4000:
        return sound
    pcm = array("h")
    pcm.frombytes(sound[: len(sound) // 2 * 2])
    steps = min(len(pcm) // 4, RATE * milliseconds // 1000)
    for n in range(steps):
        gain = n / steps
        pcm[n] = int(pcm[n] * gain)
        pcm[-1 - n] = int(pcm[-1 - n] * gain)
    return pcm.tobytes()


def system_speech_many(texts: list[str], wavs: list[Path], genders: list[str] | None = None) -> list[bool]:
    """Speaks every scene with ONE speech-engine start (starting PowerShell per scene is slow).
    Other systems speak one at a time."""
    if sys.platform != "win32":
        genders = genders or ["male"] * len(texts)
        return [bool(t.strip()) and system_speech(t, w, g) for t, w, g in zip(texts, wavs, genders)]
    folder = wavs[0].parent
    for number, (text, wav) in enumerate(zip(texts, wavs)):
        wav.with_name(f"scene{number:04d}.txt").write_text(text, encoding="utf-8")
    environment = {**os.environ, "CLARK_DIR": str(folder), "CLARK_GENDERS": ",".join(genders or [])}
    try:
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", WINDOWS_SPEECH_MANY],
                       env=environment, check=True, capture_output=True, timeout=300)
    except (OSError, subprocess.SubprocessError):
        return [False] * len(texts)
    done = []
    for number, wav in enumerate(wavs):
        made = wav.with_name(f"scene{number:04d}.wav")
        if made.exists() and made.stat().st_size > 200:
            made.replace(wav)
            done.append(True)
        else:
            done.append(False)
    return done


system_speech.many = system_speech_many


def _pcm(ffmpeg: str, source: Path) -> bytes:
    return subprocess.run([ffmpeg, "-v", "error", "-i", str(source), "-ac", "1", "-ar", str(RATE),
                           "-f", "s16le", "-"], check=True, capture_output=True, timeout=120).stdout


def find_font(bold: bool, sample: str) -> str | None:
    devanagari = any("\u0900" <= ch <= "\u097f" for ch in sample)
    windows = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    names = []
    if devanagari:
        names += [windows / "Nirmala.ttf", windows / "Nirmala.ttc",
                  Path("/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf"),
                  Path("/System/Library/Fonts/Kohinoor.ttc")]
    names += [windows / ("segoeuib.ttf" if bold else "segoeui.ttf"),
              windows / ("arialbd.ttf" if bold else "arial.ttf"),
              Path("/System/Library/Fonts/Supplemental/" + ("Arial Bold.ttf" if bold else "Arial.ttf")),
              Path("/usr/share/fonts/truetype/dejavu/" +
                   ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")),
              Path("/usr/share/fonts/truetype/liberation/" +
                   ("LiberationSans-Bold.ttf" if bold else "LiberationSans-Regular.ttf"))]
    return next((str(p) for p in names if p.exists()), None)


def load_font(path: str | None, size: int):
    return ImageFont.truetype(path, size) if path else ImageFont.load_default(size=size)


def wrap(text: str, font, width: int) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if line and font.getlength(trial) > width:
            lines.append(line)
            line = word
        else:
            line = trial
    return lines + [line] if line else lines


def caption_chunks(narration: str, per_chunk: int) -> list[list[str]]:
    chunks, current = [], []
    for word in narration.split():
        current.append(word)
        if len(current) >= per_chunk or (word[-1] in ".!?।" and len(current) >= 3):
            chunks.append(current)
            current = []
    return chunks + [current] if current else chunks


def background(width: int, height: int) -> Image.Image:
    top, bottom = (3, 12, 34), (9, 58, 140)
    column = Image.new("RGB", (1, height))
    for y in range(height):
        t = y / max(1, height - 1)
        column.putpixel((0, y), tuple(round(a + (b - a) * t) for a, b in zip(top, bottom)))
    return column.resize((width, height))


def glow(radius: int, colour: tuple, strength: int) -> Image.Image:
    size = radius * 4
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((radius, radius, radius * 3, radius * 3), fill=strength)
    mask = mask.filter(ImageFilter.GaussianBlur(radius * 0.55))
    sprite = Image.new("RGBA", (size, size), colour + (0,))
    sprite.putalpha(mask)
    return sprite


def build_scenes(script: dict) -> list[dict]:
    scenes = []
    if script.get("hook"):
        scenes.append({"heading": script["title"], "narration": script["hook"], "visual": script["title"]})
    scenes += [{"heading": s.get("heading", ""), "narration": s.get("narration", ""),
                "visual": s.get("visual", "")} for s in script.get("scenes", [])]
    if script.get("call_to_action"):
        scenes.append({"heading": "Over to you", "narration": script["call_to_action"],
                       "visual": "a friendly closing shot"})
    return [s for s in scenes if s["narration"].strip() or s["heading"].strip()]


class Mascot:
    """Clark's animated character: the hexagon ball with blinking eyes that look around, bobs, and moves
    its mouth with the voice-over (or at a steady speaking pace when there is no voice)."""

    def __init__(self):
        self.bodies: dict[int, Image.Image] = {}
        self.motion = EyeMotion()

    def draw(self, image: Image.Image, cx: float, cy: float, size: int, clock: float, level: float) -> None:
        if size not in self.bodies:
            self.bodies[size] = hex_ball("#3a8bff", size)
        sprite = self.bodies[size].copy()
        pen = ImageDraw.Draw(sprite)
        gaze = (math.sin(clock * 0.9) * 0.8, math.sin(clock * 0.6) * 0.4)
        openness = 0.08 if (clock % 3.2) < 0.12 else 1.0
        position, opened = self.motion.step(gaze, openness, 1 / FPS)
        for polygon in eye_polygons(size, gaze, opened, 1.0 + 0.06 * level, base=position):
            pen.polygon(polygon, fill=(244, 252, 255, 255), outline=(2, 8, 28, 255))
        width, height = size * 0.26, size * (0.02 + 0.17 * level)
        mouth_y = size * 0.70
        pen.ellipse((size / 2 - width / 2, mouth_y - height / 2, size / 2 + width / 2, mouth_y + height / 2),
                    fill=(10, 18, 50, 255), outline=(244, 252, 255, 255), width=max(2, size // 90))
        bob = math.sin(clock * 3) * size * 0.025 - level * size * 0.03
        image.paste(sprite, (round(cx - size / 2), round(cy - size / 2 + bob)), sprite)


class Presenter:
    """An animated cartoon person who presents the video: blinks, looks around, sways a little, raises
    an eyebrow when the voice gets strong, and moves the mouth with the voice-over."""

    LOOKS = {
        "man": {"skin": (240, 196, 160), "hair": (52, 36, 28), "shirt": (47, 125, 235), "long": False},
        "woman": {"skin": (233, 184, 150), "hair": (74, 38, 28), "shirt": (150, 70, 200), "long": True},
    }

    def __init__(self, kind: str = "man"):
        self.look = self.LOOKS.get(kind, self.LOOKS["man"])

    def draw(self, image: Image.Image, cx: float, cy: float, size: int, clock: float, level: float,
             speaking: bool = True, mirror: bool = False) -> None:
        look, k = self.look, 2                          # draw twice as big, then shrink: smooth edges
        S = size * k
        art = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        pen = ImageDraw.Draw(art)

        def box(x0, y0, x1, y1):
            return (x0 * S, y0 * S, x1 * S, y1 * S)
        ink = (30, 22, 28, 255)
        skin = look["skin"] + (255,)
        shade = tuple(max(0, c - 28) for c in look["skin"]) + (255,)
        hair = look["hair"] + (255,)
        shirt = look["shirt"] + (255,)
        if look["long"]:                                # long hair behind the head and shoulders
            pen.rounded_rectangle(box(0.20, 0.12, 0.80, 0.92), S * 0.2, fill=hair)
        pen.rounded_rectangle(box(0.08, 0.74, 0.92, 1.35), S * 0.16, fill=shirt)           # shoulders
        if speaking:                                    # the speaker gestures with one hand while talking
            lift = 0.05 * math.sin(clock * 5.0) + 0.06 * level
            shoulder, elbow, hand = (0.14 * S, 0.84 * S), (0.05 * S, 0.99 * S), ((0.10 + 0.02 * math.sin(clock * 4.0)) * S, (0.70 - lift) * S)
            pen.line([shoulder, elbow, hand], fill=shirt, width=round(S * 0.10), joint="curve")
            pen.ellipse((hand[0] - S * 0.05, hand[1] - S * 0.05, hand[0] + S * 0.05, hand[1] + S * 0.05), fill=skin)
        pen.polygon([(0.38 * S, 0.74 * S), (0.5 * S, 0.88 * S), (0.62 * S, 0.74 * S)], fill=(245, 248, 255, 255))
        pen.rectangle(box(0.43, 0.58, 0.57, 0.78), fill=shade)                              # neck
        pen.polygon([(0.40 * S, 0.74 * S), (0.5 * S, 0.84 * S), (0.60 * S, 0.74 * S), (0.57 * S, 0.70 * S),
                     (0.43 * S, 0.70 * S)], fill=skin)
        pen.ellipse(box(0.235, 0.36, 0.285, 0.50), fill=shade)                              # ears
        pen.ellipse(box(0.715, 0.36, 0.765, 0.50), fill=shade)
        pen.ellipse(box(0.27, 0.13, 0.73, 0.68), fill=skin)                                 # head
        # hair on top of the head
        pen.pieslice(box(0.25, 0.09, 0.75, 0.50), 180, 360, fill=hair)
        fringe = [(0.27, 0.33), (0.30, 0.22), (0.42, 0.17), (0.62, 0.19), (0.73, 0.33), (0.66, 0.27),
                  (0.55, 0.25), (0.45, 0.28), (0.36, 0.30)]
        pen.polygon([(x * S, y * S) for x, y in fringe], fill=hair)
        # cheeks
        pen.ellipse(box(0.30, 0.50, 0.38, 0.56), fill=tuple(min(255, c + 8) for c in (look["skin"][0] - 4, look["skin"][1] - 36, look["skin"][2] - 28)) + (255,))
        pen.ellipse(box(0.62, 0.50, 0.70, 0.56), fill=tuple(min(255, c + 8) for c in (look["skin"][0] - 4, look["skin"][1] - 36, look["skin"][2] - 28)) + (255,))
        # eyes: they follow a slow gaze and blink every few seconds
        blink = (clock % 3.4) < 0.13
        gx, gy = math.sin(clock * 0.8) * 0.012, math.sin(clock * 0.55) * 0.008
        lift = 0.012 * level
        for ex in (0.40, 0.60):
            if blink:
                pen.line(box(ex - 0.05, 0.40, ex + 0.05, 0.40), fill=ink, width=max(2, S // 110))
            else:
                pen.ellipse(box(ex - 0.055, 0.365, ex + 0.055, 0.435), fill=(255, 255, 255, 255))
                pen.ellipse(box(ex - 0.028 + gx, 0.372 + gy, ex + 0.028 + gx, 0.428 + gy), fill=(58, 40, 30, 255))
                pen.ellipse(box(ex - 0.010 + gx, 0.382 + gy, ex + 0.004 + gx, 0.396 + gy), fill=(255, 255, 255, 255))
            pen.line(box(ex - 0.06, 0.335 - lift, ex + 0.06, 0.325 - lift), fill=hair, width=max(3, S // 80))
        pen.line(box(0.5, 0.42, 0.485, 0.50), fill=shade, width=max(2, S // 140))        # nose
        pen.line(box(0.485, 0.50, 0.515, 0.50), fill=shade, width=max(2, S // 140))
        # mouth: opens with the voice
        open_by = 0.012 + 0.075 * level
        if level < 0.06:
            pen.arc(box(0.43, 0.52, 0.57, 0.62), 20, 160, fill=(170, 60, 70, 255), width=max(3, S // 90))
        else:
            pen.ellipse(box(0.45, 0.575 - open_by / 2, 0.55, 0.575 + open_by / 2), fill=(120, 28, 40, 255),
                        outline=(180, 70, 80, 255), width=max(2, S // 150))
            if open_by > 0.04:
                pen.rectangle(box(0.465, 0.575 - open_by / 2 + 0.004, 0.535, 0.575 - open_by / 2 + 0.018),
                              fill=(255, 255, 255, 255))
        if mirror:
            art = art.transpose(Image.FLIP_LEFT_RIGHT)
        sway = math.sin(clock * (2.4 if speaking else 1.3)) * (3.0 if speaking else 1.6)
        art = art.rotate(sway, resample=Image.BICUBIC, center=(S / 2, S * 0.85))
        art = art.resize((size, size), Image.LANCZOS)
        bob = math.sin(clock * (3.4 if speaking else 1.6)) * size * (0.016 if speaking else 0.008) - level * size * 0.012
        image.paste(art, (round(cx - size / 2), round(cy - size / 2 + bob)), art)


def mouth_levels(audio: bytes, frames: int) -> list[float]:
    """How loud the voice-over is in each video frame, from 0 (quiet) to 1 (loud), for the mouth."""
    pcm = array("h")
    pcm.frombytes(bytes(audio)[: len(audio) // 2 * 2])
    per_frame = max(1, RATE // FPS)
    raw = []
    for n in range(frames):
        piece = pcm[n * per_frame:(n + 1) * per_frame:8]
        raw.append(sum(abs(v) for v in piece) / len(piece) if len(piece) else 0.0)
    ranked = sorted(raw)
    peak = ranked[int(len(ranked) * 0.95)] if ranked else 1.0
    peak = max(peak, 1.0)
    levels, previous = [], 0.0
    for value in raw:
        previous = previous * 0.5 + min(1.0, value / peak) * 0.5
        levels.append(previous)
    return levels


ART_STYLE = ("Cinematic 3D animated film still in a warm Pixar-like style, expressive characters with detailed "
             "faces, rich colours, soft golden light, shallow depth of field. No text, no captions, no logos, "
             "no watermark.")


def art_prompt(scene: dict, look: str, orientation: str, title: str = "", background_only: bool = False) -> str:
    shape = {"vertical": "tall vertical 9:16 composition", "landscape": "wide 16:9 composition",
             "square": "square composition"}.get(orientation, "wide composition")
    if background_only:
        return (f"{ART_STYLE} {shape}. An empty background scene with NO people, NO characters and NO animals, "
                f"with open floor space in the lower middle. Setting and style requested by the client: {look}")
    return (f"{ART_STYLE} {shape}.\nVideo: {title}.\nThis scene: {scene.get('visual') or scene.get('heading')}. "
            f"What is being said: {scene.get('narration', '')[:200]}\n"
            + (f"The client's order for characters, look and background (follow it, and keep the same "
               f"characters and place in every scene): {look}" if look else
               "Invent likeable characters that suit the story and keep them consistent."))


def cover(picture: Image.Image, width: int, height: int) -> Image.Image:
    """Resizes a picture so it fills width x height completely, cropping the overflow in the middle."""
    picture = picture.convert("RGB")
    scale = max(width / picture.width, height / picture.height)
    picture = picture.resize((max(width, round(picture.width * scale)), max(height, round(picture.height * scale))),
                             Image.LANCZOS)
    left, top = (picture.width - width) // 2, (picture.height - height) // 2
    return picture.crop((left, top, left + width, top + height))


def camera_move(source: Image.Image, width: int, height: int, progress: float, index: int) -> Image.Image:
    """A slow push-in or pull-out with a little sideways drift, so a still picture feels alive."""
    zoom = 1 + 0.14 * (progress if index % 2 == 0 else 1 - progress)
    window_w, window_h = source.width / zoom, source.height / zoom
    drift = (progress - 0.5) * source.width * 0.05 * (1 if index % 3 else -1)
    left = (source.width - window_w) / 2 + drift
    top = (source.height - window_h) / 2
    left = min(max(0, left), source.width - window_w)
    return source.resize((width, height), Image.BILINEAR, box=(left, top, left + window_w, top + window_h))


def shade_overlay(width: int, height: int) -> Image.Image:
    """Darkens the top and bottom so the words can be read over any picture."""
    column = Image.new("L", (1, height))
    for y in range(height):
        edge = min(y, height - y) / height
        column.putpixel((0, y), round(150 * max(0.0, 1 - edge / 0.30) ** 1.6))
    return column.resize((width, height))


def render(script: dict, out_path: Path, orientation: str = "vertical", progress=None,
           speak=system_speech, character: str = "story", art=None, look: str = "") -> dict:
    scenes = build_scenes(script)
    if not scenes:
        raise ValueError("The script has no scenes.")
    width, height = SIZES.get(orientation, SIZES["vertical"])
    ffmpeg = ffmpeg_path()
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sample = " ".join(s["heading"] + s["narration"] for s in scenes)
    unit = min(width, height)
    head_font = load_font(find_font(True, sample), round(unit * 0.092))
    text_font = load_font(find_font(True, sample), round(unit * 0.060))

    with tempfile.TemporaryDirectory() as scratch:
        audio, narrated, total_frames = bytearray(), False, 0
        wavs = [Path(scratch) / f"{n}.wav" for n in range(len(scenes))]
        if character == "woman":
            genders = ["female"] * len(scenes)
        elif character == "story":                      # the man speaks the first scene, the woman the next...
            genders = ["female" if n % 2 else "male" for n in range(len(scenes))]
        else:
            genders = ["male"] * len(scenes)
        many = getattr(speak, "many", None)
        voiced = many([s["narration"] for s in scenes], wavs, genders) if many else None
        for index, scene in enumerate(scenes):
            sound = b""
            wav = wavs[index]
            ok = voiced[index] if voiced is not None else (
                bool(scene["narration"].strip()) and (
                    speak(scene["narration"], wav, genders[index]) if speak is system_speech
                    else speak(scene["narration"], wav)))
            if ok:
                sound = _fade(_pcm(ffmpeg, wav))
            if sound:
                narrated = True
                spoken = len(sound) / 2 / RATE
                length = spoken + 0.55
            else:
                spoken = max(2.2, len(scene["narration"].split()) / 2.5)
                length = spoken + 0.6
            scene["spoken"] = spoken
            scene["frames"] = round(min(length, 60) * FPS)
            wanted = round(scene["frames"] * RATE / FPS) * 2
            audio += sound[:wanted] + bytes(max(0, wanted - len(sound)))
            total_frames += scene["frames"]
            if total_frames > FPS * 300:
                raise ValueError("The video would be longer than 5 minutes. Shorten the script.")
        track = Path(scratch) / "voice.wav"
        with wave.open(str(track), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(RATE)
            handle.writeframes(bytes(audio))

        pictures: list = [None] * len(scenes)
        art_note = ""
        story = character == "story"
        story_bg = None
        if story:
            if art is not None and look.strip():          # the client described a place: try to draw it
                try:
                    data = art(art_prompt({"visual": look, "heading": ""}, look, orientation, script.get("title", ""),
                                          background_only=True))
                    story_bg = cover(Image.open(io.BytesIO(data)), round(width * 1.15), round(height * 1.15))
                except Exception as error:
                    art_note = (f"The background picture could not be drawn ({str(error)[:120]}), "
                                "so a matching drawn background is used.")
            if story_bg is None:
                story_bg = scenery.background(scenery.pick(f"{look} {script.get('title', '')} " + " ".join(
                    sc.get("heading", "") for sc in script.get("scenes", []))), round(width * 1.15), round(height * 1.15))
            story_bg = Image.blend(story_bg, Image.new("RGB", story_bg.size, (8, 14, 36)), 0.30)   # keeps the words readable
            art = None
        if art is not None:
            from concurrent.futures import ThreadPoolExecutor

            def draw_scene(n):
                try:
                    data = art(art_prompt(scenes[n], look, orientation, script.get("title", "")))
                    return cover(Image.open(io.BytesIO(data)), round(width * 1.3), round(height * 1.3))
                except Exception as error:          # no picture access, quota, a blocked prompt...
                    return str(error)[:160]
            with ThreadPoolExecutor(max_workers=3) as pool:
                results = list(pool.map(draw_scene, range(len(scenes))))
            pictures = [r if isinstance(r, Image.Image) else None for r in results]
            failures = [r for r in results if not isinstance(r, Image.Image)]
            if failures:
                art_note = (f"{len(failures)} of {len(scenes)} scene pictures could not be drawn "
                            f"({failures[0]}); those scenes show the cartoon presenter instead.")
        shade = shade_overlay(width, height) if (story or any(p is not None for p in pictures)) else None
        cast = [Presenter("man"), Presenter("woman")]
        levels = mouth_levels(audio, total_frames) if narrated else []
        mascot = Mascot() if character == "ball" else Presenter(character if character in Presenter.LOOKS else "man")
        base = background(width, height)
        # The soft glows are blurry anyway, so they are moved on a small picture and scaled up.
        shrink = 4
        small_base = base.resize((width // shrink, height // shrink))
        orbs = [(glow(unit // 4 // shrink, (30, 130, 255), 120), 0.12, 0.18, 0.31),
                (glow(unit // 5 // shrink, (0, 210, 255), 85), 0.88, 0.55, 0.23),
                (glow(unit // 3 // shrink, (60, 70, 230), 90), 0.35, 0.95, 0.17)]
        partial = out_path.with_name(out_path.stem + ".part.mp4")
        errors = open(Path(scratch) / "ffmpeg.log", "w+b")
        encoder = subprocess.Popen(
            [ffmpeg, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
             "-s", f"{width}x{height}", "-r", str(FPS), "-i", "-", "-i", str(track),
             "-c:v", "libx264", "-preset", "ultrafast", "-crf", "24", "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-b:a", "128k", "-shortest", "-movflags", "+faststart", str(partial)],
            stdin=subprocess.PIPE, stderr=errors)
        try:
            done = 0
            margin = round(width * 0.08)
            for index, scene in enumerate(scenes):
                # Heading drawn once per scene, then slid and faded into place.
                lines = wrap(scene["heading"], head_font, width - 2 * margin)[:4]
                step = round(head_font.size * 1.22)
                heading = Image.new("RGBA", (width, step * max(1, len(lines)) + 20), (0, 0, 0, 0))
                pen = ImageDraw.Draw(heading)
                for row, line in enumerate(lines):
                    pen.text((width / 2, row * step), line, font=head_font, fill=WHITE, anchor="ma")
                head_y = round(height * (0.20 if height > width else 0.17))
                picture = pictures[index]
                if picture is not None:
                    head_y = round(height * 0.07)
                caption_top = height * (0.64 if height > width else 0.66)
                room = caption_top - (head_y + heading.height + 60)
                mascot_size = int(min(width * (0.56 if story else 0.62), room * 1.12)) // 2 * 2
                chunks = caption_chunks(scene["narration"], 6 if height >= width else 10)
                weights = [sum(len(w) + 1 for w in c) for c in chunks]
                total_weight = sum(weights) or 1
                for frame in range(scene["frames"]):
                    now = frame / FPS
                    clock = done / FPS
                    small = small_base.copy()
                    for sprite, x, y, speed in orbs:
                        dx = math.sin(clock * speed * 2) * width * 0.08 / shrink
                        dy = math.cos(clock * speed * 1.6) * height * 0.04 / shrink
                        small.paste(sprite, (round(x * width / shrink - sprite.width / 2 + dx),
                                             round(y * height / shrink - sprite.height / 2 + dy)), sprite)
                    if story:
                        image = camera_move(story_bg, width, height, frame / max(1, scene["frames"] - 1), index)
                        image.paste((4, 10, 28), (0, 0), shade)
                    elif picture is not None:
                        image = camera_move(picture, width, height, frame / max(1, scene["frames"] - 1), index)
                        image.paste((4, 10, 28), (0, 0), shade)
                    else:
                        image = small.resize((width, height), Image.BILINEAR)
                    pen = ImageDraw.Draw(image)
                    # story-style progress segments
                    gap, usable = 8, width - 2 * margin
                    segment = (usable - gap * (len(scenes) - 1)) / len(scenes)
                    for n in range(len(scenes)):
                        x = margin + n * (segment + gap)
                        pen.rounded_rectangle((x, 40, x + segment, 48), 4, fill=(40, 74, 128))
                        share = 1 if n < index else (frame + 1) / scene["frames"] if n == index else 0
                        if share:
                            pen.rounded_rectangle((x, 40, x + max(8, segment * share), 48), 4, fill=CYAN)
                    if mascot_size >= 120 and picture is None:
                        speaking = now < scene["spoken"]
                        if levels:
                            level = levels[min(done, len(levels) - 1)] if speaking else 0.0
                        else:
                            level = (0.5 + 0.5 * math.sin(clock * 15)) * 0.8 if speaking else 0.0
                        middle = head_y + heading.height + 30 + room / 2
                        if story:
                            # two characters take turns: one speaks (and gestures), the other listens
                            slide = 1 - (1 - min(1, now / 0.7)) ** 3
                            for slot, share in enumerate((0.27, 0.73)):
                                talking = index % 2 == slot
                                cast[slot].draw(image, width * share + (1 - slide) * width * 0.5 * (-1 if slot == 0 else 1),
                                                middle, mascot_size, clock + slot * 0.8, level if talking else 0.0,
                                                speaking=talking, mirror=slot == 1)
                        else:
                            mascot.draw(image, width / 2, middle, mascot_size, clock, level)
                    ease = 1 - (1 - min(1, now / 0.45)) ** 3
                    layer = heading
                    if ease < 1:
                        layer = heading.copy()
                        layer.putalpha(heading.getchannel("A").point(lambda a: round(a * ease)))
                    image.paste(layer, (0, head_y + round((1 - ease) * 50)), layer)
                    bar = round(width * 0.22 * ease)
                    line_y = head_y + heading.height + 8
                    if lines and bar:
                        pen.rounded_rectangle((width / 2 - bar / 2, line_y, width / 2 + bar / 2,
                                               line_y + 8), 4, fill=CYAN)
                    if chunks:
                        # which caption and which word is being spoken now
                        position = min(0.999, now / max(0.1, scene["spoken"])) * total_weight
                        number = 0
                        while number < len(chunks) - 1 and position >= weights[number]:
                            position -= weights[number]
                            number += 1
                        words, run, active = chunks[number], 0, len(chunks[number]) - 1
                        for w, word in enumerate(words):
                            run += len(word) + 1
                            if position < run:
                                active = w
                                break
                        rows = wrap(" ".join(words), text_font, width - 2 * margin - 40)
                        row_step = round(text_font.size * 1.4)
                        box_h = row_step * len(rows) + 48
                        top = round(height * (0.64 if height > width else 0.66))
                        top = min(top, height - box_h - 30)
                        pen.rounded_rectangle((margin, top, width - margin, top + box_h), 28,
                                              fill=(4, 20, 52), outline=(44, 112, 210), width=2)
                        counter = 0
                        for row, text in enumerate(rows):
                            x = width / 2 - text_font.getlength(text) / 2
                            for word in text.split():
                                colour = WHITE if counter < active else CYAN if counter == active else DIM
                                pen.text((x, top + 24 + row * row_step), word, font=text_font, fill=colour)
                                x += text_font.getlength(word + " ")
                                counter += 1
                    encoder.stdin.write(image.tobytes())
                    done += 1
                    if progress and done % FPS == 0:
                        progress(done * 100 / total_frames)
            encoder.stdin.close()
            if encoder.wait(timeout=600) != 0:
                errors.seek(0)
                raise RuntimeError("Video encoding failed: " +
                                   errors.read().decode(errors="replace")[-300:])
            partial.replace(out_path)
        except BrokenPipeError:
            errors.seek(0)
            raise RuntimeError("Video encoding failed: " +
                               errors.read().decode(errors="replace")[-300:]) from None
        finally:
            if encoder.poll() is None:
                encoder.kill()
                encoder.wait()
            errors.close()
            partial.unlink(missing_ok=True)
    return {"path": str(out_path), "duration": round(total_frames / FPS, 2), "narrated": narrated,
            "art_note": art_note}
