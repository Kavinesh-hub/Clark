"""Video scripts and the video queue."""
from __future__ import annotations

import json
import re
from pathlib import Path

from .store import Store, stamp

_STRING = {"type": "string"}
SCRIPT_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["title", "hook", "scenes", "call_to_action", "caption", "hashtags"],
    "properties": {
        "title": _STRING, "hook": _STRING, "call_to_action": _STRING, "caption": _STRING,
        "hashtags": {"type": "array", "items": _STRING},
        "scenes": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["heading", "narration", "visual"],
            "properties": {"heading": _STRING, "narration": _STRING, "visual": _STRING}}},
    },
}


def script_from_text(title: str, text: str) -> dict:
    """Make a script from the user's own words, so videos work without an API key."""
    sentences = [s.strip() for s in re.split(r"(?<=[.!?।])\s+|\n+", text or "") if s.strip()]
    if not sentences:
        raise ValueError("Write the words you want in the video.")
    groups, current = [], ""
    for sentence in sentences:
        if current and len(current.split()) + len(sentence.split()) > 28:
            groups.append(current)
            current = ""
        current = f"{current} {sentence}".strip()
    groups.append(current)
    title = (title or " ".join(sentences[0].split()[:6])).strip(" .")
    scenes = [{"heading": " ".join(g.split()[:5]).strip(" .,!?"), "narration": g, "visual": ""}
              for g in groups[:20]]
    return {"title": title, "hook": "", "scenes": scenes, "call_to_action": "",
            "caption": title, "hashtags": []}


def to_markdown(script: dict) -> str:
    lines = [f"# {script['title']}", ""]
    if script.get("hook"):
        lines += [f"HOOK: {script['hook']}", ""]
    for number, scene in enumerate(script.get("scenes", []), 1):
        lines += [f"## Scene {number}: {scene['heading']}", scene["narration"]]
        if scene.get("visual"):
            lines.append(f"Visual: {scene['visual']}")
        lines.append("")
    if script.get("call_to_action"):
        lines += [f"CALL TO ACTION: {script['call_to_action']}", ""]
    lines += [f"Caption: {script.get('caption', '')}",
              " ".join("#" + h.lstrip("#") for h in script.get("hashtags", []))]
    return "\n".join(lines).strip() + "\n"


class Studio:
    def __init__(self, store: Store, brain, folder: Path, renderer=None):
        self.store, self.brain = store, brain
        self.folder = folder / "videos"
        self.renderer = renderer

    def save_script(self, script: dict, topic: str) -> int:
        return self.store.insert(
            "INSERT INTO scripts(title,topic,data,created) VALUES(?,?,?,?)",
            (script["title"], topic, json.dumps(script, ensure_ascii=False), stamp()))

    def write_script(self, topic: str, seconds: int = 45, platform: str = "YouTube Shorts / Reels",
                     language: str = "English") -> dict:
        topic = (topic or "").strip()
        if not topic:
            raise ValueError("What should the video be about?")
        seconds = min(180, max(15, int(seconds or 45)))
        script = self.brain.ask_json(
            f"Write a video script about: {topic}\nPlatform: {platform}. Language: {language}.\n"
            f"Length: about {seconds} seconds when read aloud (roughly {int(seconds * 2.3)} spoken "
            "words in total, including hook and call to action).\nOpen with a hook that earns the "
            "next three seconds. Each scene has a heading of at most 6 words, narration in natural "
            "spoken language without emojis, and a one-line visual suggestion. Do not invent "
            "statistics, quotes or prices.", SCRIPT_SCHEMA)
        if not script.get("scenes"):
            raise ValueError("The script came back empty. Please try again.")
        return {"id": self.save_script(script, topic), **script}

    def script(self, script_id: int | None = None) -> dict:
        row = (self.store.one("SELECT * FROM scripts WHERE id=?", (int(script_id),)) if script_id
               else self.store.one("SELECT * FROM scripts ORDER BY id DESC LIMIT 1"))
        if not row:
            raise ValueError("I can't find that script.")
        return {"id": row["id"], **json.loads(row["data"])}

    def request_video(self, topic: str = "", script_id: int | None = None, text: str = "",
                      orientation: str = "vertical", seconds: int = 45,
                      language: str = "English", character: str = "", look: str = "") -> dict:
        if character not in ("story", "scenes", "man", "woman", "ball"):
            character = "story"
        if orientation not in ("vertical", "landscape", "square"):
            orientation = "vertical"
        if text.strip():
            script_id = self.save_script(script_from_text(topic, text), topic or "My words")
        if script_id:
            topic = self.script(script_id)["title"]
        elif not topic.strip():
            raise ValueError("Give me a topic, your own text, or a script number.")
        elif not self.brain.available:
            raise ValueError("Writing a script needs the free Gemini key (Settings). You can paste your own text instead.")
        options = {"orientation": orientation, "seconds": seconds, "language": language, "character": character,
                   "look": (look or "").strip()[:600]}
        video_id = self.store.insert(
            "INSERT INTO videos(topic,options,script_id,status,created) VALUES(?,?,?,?,?)",
            (topic.strip(), json.dumps(options), script_id, "queued", stamp()))
        return {"video_id": video_id, "status": "queued",
                "note": "It appears in the Studio tab when it is ready."}

    def requeue_interrupted(self) -> None:
        self.store.execute("UPDATE videos SET status='queued', progress=0 "
                           "WHERE status IN ('writing','rendering')")

    def process_next(self) -> bool:
        job = self.store.one("SELECT * FROM videos WHERE status='queued' ORDER BY id LIMIT 1")
        if not job or not self.store.execute(
                "UPDATE videos SET status='writing' WHERE id=? AND status='queued'", (job["id"],)):
            return False

        def update(**values):
            columns = ",".join(f"{k}=?" for k in values)
            self.store.execute(f"UPDATE videos SET {columns} WHERE id=?",
                               (*values.values(), job["id"]))

        try:
            options = json.loads(job["options"])
            if job["script_id"]:
                script = self.script(job["script_id"])
            else:
                script = self.write_script(job["topic"], options["seconds"],
                                           language=options["language"])
                update(script_id=script["id"])
            update(status="rendering")
            render = self.renderer
            if render is None:
                try:
                    from .video import render  # Pillow is only needed for videos
                except ImportError:
                    raise RuntimeError("Video tools are missing (Pillow / imageio-ffmpeg). "
                                       "Run the setup file again, then retry.") from None
            name = f"video-{job['id']}.mp4"
            extra = {}
            if self.renderer is None:
                extra = {"character": options.get("character", "man")}
                if options.get("character") in ("scenes", "story") and self.brain.available:
                    extra["art"] = lambda prompt: self.brain.generate_image(prompt)[0]
                extra["look"] = options.get("look", "")
                if options.get("character") == "scenes" and not self.brain.available:
                    extra["character"] = "story"
            result = render(script, self.folder / name, options["orientation"],
                            progress=lambda percent: update(progress=int(percent)), **extra)
            note = " ".join(x for x in (
                "" if result.get("narrated") else
                "Made without a voice-over: no speech engine was found on this computer.",
                result.get("art_note", "")) if x)
            update(status="ready", progress=100, file=name, message=note)
            self.store.notify("video", "Video ready", script["title"],
                              f"Boss, your video {script['title']} is ready.")
        except Exception as error:
            update(status="failed", message=str(error)[:300])
            self.store.notify("video", "Video failed", str(error)[:200],
                              "Boss, I could not finish your video.")
        return True

    def overview(self) -> dict:
        return {
            "videos": self.store.query("SELECT id,topic,status,progress,file,message,script_id "
                                       "FROM videos ORDER BY id DESC LIMIT 20"),
            "scripts": self.store.query("SELECT id,title,created FROM scripts ORDER BY id DESC LIMIT 20"),
        }
