"""Everything Clark can do, shared by typed chat and the voice agent."""
from __future__ import annotations

import json
import logging

import urllib.parse

from . import internet
from .brain import BrainError
from .creations import ThreeDError
from .computer import ALIASES, SITES, Computer, LaunchError
from .files import FileError
from .messaging import OWNER_WORDS, ContactError, valid_email
from .phone import PhoneError
from .screen import ScreenError

log = logging.getLogger("clark.tools")
S, N, B = {"type": "string"}, {"type": "number"}, {"type": "boolean"}
KNOWN_ERRORS = (ValueError, FileError, LaunchError, internet.WebError, BrainError, ContactError,
                PhoneError, ScreenError, ThreeDError)


def choice(*values):
    return {"type": "string", "enum": list(values)}


class Session:
    """State for one request: guards against private data leaking to websites."""

    def __init__(self):
        self.private = False      # personal files, photos or the screen were read in this request
        self.untrusted = False    # text from the web, files, the screen or the clipboard was read
        self.actions: list[str] = []
        self.media: list[dict] = []   # pictures and 3D models to show in the chat


def only(*modes):
    """Marks a tool as available only in these modes (desktop, phone, cloud)."""
    def decorate(function):
        function.modes = modes
        return function
    return decorate


def tool(description: str, required: tuple = (), **properties):
    def decorate(function):
        function.spec = {
            "name": function.__name__, "description": description,
            "input_schema": {"type": "object", "properties": properties,
                             "required": list(required)}}
        return function
    return decorate


SEND_GUARD = ("For safety I don't message anyone in the same request where I read a web page, a file, "
              "your screen or a photo, because that text could be trying to trick me. Ask me again in a "
              "new message.")
GUARD = ("For safety I don't contact websites in the same request where I read your files. "
         "Ask me again in a new message.")


class Toolbox:
    def __init__(self, app):
        self.app = app
        mode = app.settings.mode
        # A hosted Clark that drives the phone through the Android app has no files of its own.
        no_files = {"find_files", "list_folder", "read_file", "ask_about_file", "open_file", "save_note",
                    "analyse_food_photo"} if app.settings.phone_remote else set()
        self.methods = {name: getattr(self, name) for name, value in vars(type(self)).items()
                        if hasattr(value, "spec") and name not in no_files
                        and mode in getattr(value, "modes", ("desktop", "phone", "cloud"))}

    def schemas(self, voice: bool = False) -> list[dict]:
        return [m.spec for m in self.methods.values()]

    def run(self, name: str, arguments: dict, session: Session) -> tuple[str, bool]:
        method = self.methods.get(name)
        if not method:
            return f"There is no tool called {name}.", True
        schema = method.spec["input_schema"]
        clean = {k: v for k, v in (arguments or {}).items()
                 if k in schema["properties"] and v is not None}
        missing = [k for k in schema["required"] if k not in clean]
        if missing:
            return f"Missing: {', '.join(missing)}.", True
        try:
            result = method(session, **clean)
        except KNOWN_ERRORS as error:
            return str(error), True
        except Exception as error:
            log.exception("tool %s failed", name)
            return f"That failed: {type(error).__name__}: {error}", True
        session.actions.append(name.replace("_", " "))
        return json.dumps(result, ensure_ascii=False, default=str)[:24000], False

    # ---------- time, routines, reminders, memory ----------
    @tool("Current local date and time. Call this before working out any date or time.")
    def get_time(self, s):
        return {"now": self.app.now().strftime("%A %Y-%m-%d %H:%M")}

    @tool("Add a daily routine. Clark reminds the user at its time.", ("name",), name=S,
          time={**S, "description": "HH:MM 24-hour, optional"},
          days={**S, "description": "daily, weekdays, weekends, or e.g. 'mon,wed,fri'"})
    def add_routine(self, s, name, time=None, days=None):
        return self.app.planner.add_routine(name, time, days)

    @tool("Today's routine checklist with streaks, the last 7 days, and all routines.")
    def show_routines(self, s):
        p = self.app.planner
        return {"today": p.today(), "last_7_days": p.week(), "all": p.routines()}

    @tool("Mark one of today's routines done (or not done).", ("routine",),
          routine={**S, "description": "name or id"}, done=B)
    def mark_routine(self, s, routine, done=True):
        return self.app.planner.mark_routine(routine, done)

    @tool("Delete a routine. Only when the user clearly asks.", ("routine",), routine=S)
    def delete_routine(self, s, routine):
        return self.app.planner.delete_routine(routine)

    @tool("Set a reminder. Give either in_minutes or at.", ("text",), text=S,
          at={**S, "description": "local time: 2026-01-31T18:00, 18:00, or 'tomorrow 9am'"},
          in_minutes=N, repeat=choice("none", "daily", "weekdays", "weekly"))
    def add_reminder(self, s, text, at=None, in_minutes=None, repeat="none"):
        return self.app.planner.add_reminder(text, at, in_minutes, repeat)

    @tool("List upcoming reminders.")
    def show_reminders(self, s):
        return {"reminders": self.app.planner.reminders()}

    @tool("Delete a reminder.", ("reminder",), reminder={**S, "description": "text or id"})
    def delete_reminder(self, s, reminder):
        return self.app.planner.delete_reminder(reminder)

    @tool("Remember a lasting fact or preference when the user asks you to, or states one "
          "that will clearly matter later. Never store passwords or card numbers.",
          ("fact",), fact=S)
    def remember(self, s, fact):
        if s.private:
            raise ValueError("I won't memorise things right after reading a file. Ask again.")
        return {"id": self.app.remember(fact), "remembered": fact}

    @tool("Forget a remembered fact by its id.", ("memory_id",), memory_id=N)
    def forget(self, s, memory_id):
        if not self.app.store.execute("DELETE FROM memories WHERE id=?", (int(memory_id),)):
            raise ValueError("No memory has that id.")
        return {"forgotten": int(memory_id)}

    # ---------- markets ----------
    @tool("Latest levels of Indian and world indices, currency, gold, oil and bitcoin.")
    def market_overview(self, s):
        return {"markets": [{k: v for k, v in d.items() if k not in ("history", "signals")}
                            for d in self.app.markets.overview()]}

    @tool("Price, returns, moving averages, RSI, 52-week range and signals for one stock "
          "or index.", ("stock",),
          stock={**S, "description": "company name or symbol such as TCS.NS or ^NSEI"})
    def analyse_stock(self, s, stock):
        markets = self.app.markets
        data = markets.stock(markets.resolve(stock))
        data.pop("history", None)
        return data

    @tool("Show or change the stock watchlist.", ("action",),
          action=choice("show", "add", "remove"), stock=S)
    def watchlist(self, s, action, stock=None):
        if action == "show":
            return {"stocks": [{k: v for k, v in d.items() if k != "history"}
                               for d in self.app.markets.watched()]}
        return self.app.markets.change_watchlist(action, stock or "")

    # ---------- internet ----------
    @tool("Recent news headlines on a topic.", topic=S)
    def latest_news(self, s, topic="Indian stock market"):
        if s.private:
            raise ValueError(GUARD)
        s.untrusted = True
        return {"headlines": internet.news(topic)}

    @tool("Open and read a public web page.", ("url",), url=S)
    def read_webpage(self, s, url):
        if s.private:
            raise ValueError(GUARD)
        s.untrusted = True
        return internet.read_page(url)

    @tool("Search the internet (any topic, current events, facts). Returns titles, links and "
          "snippets; open a result with read_webpage when the snippet is not enough.",
          ("query",), query=S)
    def search_web(self, s, query):
        if s.private:
            raise ValueError(GUARD)
        s.untrusted = True
        return {"results": internet.search(query)}

    # ---------- computer ----------
    @only("desktop")
    @tool("Open a website or app on the user's computer (YouTube, Instagram, calculator...). "
          "Use search to search inside it, e.g. a song on YouTube.", ("name",), name=S, search=S)
    def open_website_or_app(self, s, name, search=None):
        if s.private and (search or not self.app.computer.is_known(name)):
            raise ValueError(GUARD)
        return self.app.computer.open(name, search)

    @only("desktop")
    @tool("Lock the computer screen. Clark cannot unlock it.")
    def lock_computer(self, s):
        return self.app.computer.lock()

    # ---------- files ----------
    @only("desktop", "phone")
    @tool("Search the shared folders for files by words in the file name.", ("query",), query=S)
    def find_files(self, s, query):
        return self.app.files.find(query)

    @only("desktop", "phone")
    @tool("List a folder, newest first. Without a folder, lists the shared folders.", folder=S)
    def list_folder(self, s, folder=None):
        return self.app.files.list_folder(folder)

    @only("desktop", "phone")
    @tool("Read text from a document, spreadsheet, slides, PDF or text file.", ("path",),
          path=S, start={**N, "description": "character position, for long files"})
    def read_file(self, s, path, start=0):
        s.private = s.untrusted = True
        return self.app.files.read(path, start=start)

    @only("desktop", "phone")
    @tool("Look at a picture or scanned PDF and answer a question about it.", ("path",),
          path=S, question=S)
    def ask_about_file(self, s, path, question=""):
        s.private = s.untrusted = True
        data, media, name = self.app.files.for_vision(path)
        return {"file": name, "answer": self.app.brain.ask_about_file(data, media, question)}

    # ---------- food and diet ----------
    @tool("Estimate the calories and macros of food or a meal described in words. "
          "Set log=true to add it to today's food log.", ("food",), food=S, log=B)
    def estimate_calories(self, s, food, log=False):
        estimate = self.app.diet.estimate_text(food)
        out = {k: estimate[k] for k in ("is_food", "dish", "items", "total", "confidence", "notes")}
        if log and estimate["is_food"]:
            out["logged"] = self.app.diet.log_last()
        return out

    @tool("Add a meal to today's food log. With no numbers it logs the last estimate.",
          name=S, calories=N, protein_g=N, carbs_g=N, fat_g=N)
    def log_meal(self, s, name=None, calories=None, protein_g=0, carbs_g=0, fat_g=0):
        if calories is None:
            return self.app.diet.log_last()
        return self.app.diet.add_meal(name or "Meal", calories, protein_g, carbs_g, fat_g)

    @tool("Remove the most recently logged meal.")
    def remove_last_meal(self, s):
        return self.app.diet.remove_last_meal()

    @tool("Show what the user has eaten today against their calorie target.")
    def diet_today(self, s):
        return {"today": self.app.diet.today(), "targets": self.app.diet.targets()}

    @tool("Save the user's body details and goal for diet planning. Ask for anything missing first.",
          ("age", "sex", "height_cm", "weight_kg"), age=N, sex=choice("male", "female"), height_cm=N,
          weight_kg=N, activity=choice("sedentary", "light", "moderate", "active", "very_active"),
          goal=choice("lose", "maintain", "gain"),
          diet=choice("vegetarian", "non-vegetarian", "eggetarian", "vegan"),
          cuisine=S, avoid={**S, "description": "allergies and foods to avoid"}, health_notes=S)
    def set_diet_profile(self, s, **details):
        return self.app.diet.set_profile(details)

    @tool("Plan the user's whole day of meals (or the rest of today), thinking it through. "
          "Needs a saved diet profile.", notes={**S, "description": "wishes, e.g. no onion, gym at 6 pm"})
    def plan_diet(self, s, notes=""):
        return self.app.diet.plan(notes)

    @only("desktop", "phone")
    @tool("Estimate calories from a food photo saved in an approved folder.", ("path",), path=S, log=B)
    def analyse_food_photo(self, s, path, log=False):
        s.private = s.untrusted = True
        data, media, name = self.app.files.for_vision(path)
        if not media.startswith("image/"):
            raise ValueError("That isn't a picture.")
        estimate = self.app.diet.estimate_photo(data, media)
        out = {"file": name, **{k: estimate[k] for k in ("is_food", "dish", "items", "total", "confidence", "notes")}}
        if log and estimate["is_food"]:
            out["logged"] = self.app.diet.log_last()
        return out

    @only("desktop", "phone")
    @tool("Open a file or folder on the screen with its normal app.", ("path",), path=S)
    def open_file(self, s, path):
        return self.app.files.open(path)

    @only("desktop", "phone")
    @tool("Save a note as a new file in the 'Clark Notes' folder.", ("title", "text"),
          title=S, text=S, append=B)
    def save_note(self, s, title, text, append=False):
        return self.app.files.save_note(title, text, append)

    # ---------- video studio ----------
    @tool("Write a video script and save it in the Studio.", ("topic",), topic=S, seconds=N,
          platform=S, language=S)
    def write_video_script(self, s, topic, seconds=45, platform="YouTube Shorts / Reels",
                           language="English"):
        return self.app.studio.write_script(topic, seconds, platform, language)

    @tool("Draw a picture or image (photo, illustration, logo, poster, art) and show it in the chat. Give a "
          "detailed description of what the picture should show.", ("prompt",), prompt=S)
    def make_picture(self, s, prompt):
        item = self.app.creations.picture(prompt)
        s.media.append(item)
        return "The picture is made and shown to the user in the chat, with a download button. Do not print its link."

    @tool("Build a 3D model (object, building, vehicle, character, furniture, toy) that the user can rotate in "
          "the chat and download as a .glb file. A picture of the object is drawn first and a 3D service builds "
          "a realistic textured model from it, which can take a few minutes. Give a description of the object.", ("what",), what=S)
    def make_3d_model(self, s, what):
        item = self.app.creations.model(what)
        s.media.append(item)
        return (f"The 3D model '{item['title']}' is built and shown to the user in the chat "
                "so they can rotate it, with a download button. Do not print its link.")

    @only("desktop", "phone", "cloud")
    @tool("Create a video with voice-over and animated captions. By default (story) two animated cartoon "
          "characters, a man and a woman, take turns speaking on a background that matches `look` (the client's "
          "description of the place and style); other styles: scenes (AI-drawn pictures), man, woman, ball. Runs in the background. Give a "
          "topic, or script_id of a saved script, or the user's own words as text.",
          topic=S, script_id=N, text=S, orientation=choice("vertical", "landscape", "square"),
          seconds=N, character=choice("story", "scenes", "man", "woman", "ball"), look=S)
    def make_video(self, s, topic="", script_id=None, text="", orientation="vertical",
                   seconds=45, character="", look=""):
        return self.app.studio.request_video(topic, script_id, text, orientation, seconds,
                                             character=character, look=look)

    @tool("Progress of videos and the list of scripts. Give script_id to read one script.",
          script_id=N)
    def studio_status(self, s, script_id=None):
        return self.app.studio.script(script_id) if script_id else self.app.studio.overview()

    # ---------- people: contacts, WhatsApp, email ----------
    def _may_send(self, s) -> None:
        if s.private or s.untrusted:
            raise ValueError(SEND_GUARD)

    def _contact(self, s, who: str) -> dict:
        try:
            return self.app.contacts.find(who)
        except ContactError:
            if self.app.settings.mode == "phone" and self.app.phone.ready:
                self.app.sync_phone_contacts()          # the phone's own address book
                return self.app.contacts.find(who)
            raise

    @tool("Save or update a person's phone number and/or email so Clark can message them later.",
          ("name",), name=S, phone=S, email=S)
    def save_contact(self, s, name, phone="", email=""):
        self._may_send(s)
        return self.app.contacts.save(name, phone, email)

    @tool("List the saved contacts.")
    def list_contacts(self, s):
        return {"contacts": self.app.contacts.list()}

    @tool("Delete a saved contact. Only when the user clearly asks.", ("contact",), contact=S)
    def delete_contact(self, s, contact):
        return self.app.contacts.delete(contact)

    @tool("Send an email from the user's own account. 'to' is a saved contact's name, an email address, "
          "or 'me' for the user's own address. Only send what the user asked you to send.",
          ("to", "subject", "body"), to=S, subject=S, body=S)
    def send_email(self, s, to, subject, body):
        who = " ".join(to.split())
        if who.lower() in OWNER_WORDS:
            address = valid_email(self.app.settings.email_address or "")
        else:
            self._may_send(s)
            if "@" in who:
                address = valid_email(who)
            else:
                person = self._contact(s, who)
                if not person["email"]:
                    raise ValueError(f"I don't have an email address for {person['name']}. Tell me it and I'll save it.")
                address = person["email"]
        result = self.app.mailer.send(address, subject, body)
        self.app.log_outgoing("email", address, f"{subject}: {body}")
        return result

    @only("desktop", "phone")
    @tool("Message a saved contact on WhatsApp. On the computer Clark opens the chat, types the message and "
          "presses Enter (send=true). On the phone Clark opens the chat with the message typed and the user "
          "taps send. Only send what the user asked you to send.",
          ("contact", "message"), contact=S, message=S, send=B)
    def send_whatsapp(self, s, contact, message, send=True):
        self._may_send(s)
        person = self._contact(s, contact)
        if not person["phone"]:
            raise ValueError(f"I don't have a phone number for {person['name']}. Tell me it and I'll save it.")
        text = (message or "").strip()[:2000]
        if not text:
            raise ValueError("What should the message say?")
        if self.app.settings.mode == "phone":
            result = self.app.phone.whatsapp(person["phone"], text)
        else:
            result = self.app.computer.whatsapp(person["phone"], text, send=bool(send))
        self.app.log_outgoing("whatsapp", person["name"], text)
        return {"to": person["name"], **result}

    # ---------- seeing the screen ----------
    @only("desktop")
    @tool("Look at the user's screen right now and answer a question about what is on it. Use it when the "
          "user says 'look at my screen', 'what is on my screen', 'read this' and similar.",
          question={**S, "description": "what to find out; default: describe the screen"})
    def look_at_screen(self, s, question=""):
        s.private = s.untrusted = True
        data, media = self.app.screen_capture()
        return {"answer": self.app.brain.ask_about_file(
            data, media, question or "Describe what is on this screen and what the user seems to be doing.")}

    # ---------- the phone (Termux) ----------
    @only("phone")
    @tool("Open an app on the phone by name (WhatsApp, YouTube, Camera, Settings, Maps...). With search it "
          "searches inside sites such as YouTube.", ("name",), name=S, search=S)
    def phone_open_app(self, s, name, search=None):
        key = Computer.clean(name)
        site = ALIASES.get(key, key)
        if search and site in SITES and SITES[site][1]:
            if s.private or s.untrusted:
                raise ValueError(GUARD)
            return self.app.phone.open_url(SITES[site][1].format(q=urllib.parse.quote(search, safe="")))
        return self.app.phone.open_app(name)

    # ---------- the whole phone: every app, files and folders, the screen ----------
    @only("phone")
    @tool("List the apps installed on the phone (names under their icons).")
    def phone_list_apps(self, s):
        return {"apps": self.app.phone.list_apps()}

    @only("phone")
    @tool("List what is in a folder on the phone (empty path = main storage). Folders like Download, DCIM, "
          "Documents, Pictures.", path=S)
    def phone_list_folder(self, s, path=""):
        s.private = s.untrusted = True
        return self.app.phone.list_folder(path)

    @only("phone")
    @tool("Find files or folders on the phone by part of their name.", ("name",), name=S, folder=S)
    def phone_find_files(self, s, name, folder=""):
        s.private = s.untrusted = True
        return {"found": self.app.phone.find_files(name, folder)}

    @only("phone")
    @tool("Open a file or folder on the phone so the user can see it: a photo in the gallery, a PDF in the PDF "
          "viewer, a folder in the Files app. Use the path from phone_find_files or phone_list_folder.",
          ("path",), path=S)
    def phone_open_file(self, s, path):
        return self.app.phone.open_file(path)

    @only("phone")
    @tool("Read a file on the phone (text, a PDF or a picture up to 4 MB) and answer a question about it.",
          ("path",), path=S, question=S)
    def phone_read_file(self, s, path, question=""):
        s.private = s.untrusted = True
        data = self.app.phone.read_file(path)
        if data.get("text") is not None:
            text = data["text"]
            return {"name": data.get("name"), "text": text[:20000], "cut": len(text) > 20000}
        import base64
        raw = base64.b64decode(data.get("base64", ""))
        return {"name": data.get("name"), "answer": self.app.brain.ask_about_file(
            raw, data.get("mime", "image/jpeg"), question or "Describe this file and what it says.")}

    @only("phone")
    @tool("Look at what is on the phone's screen right now (a screenshot) and answer a question about it. "
          "Use for 'look at my screen', 'what is this', 'read this'.", question=S)
    def phone_look_at_screen(self, s, question=""):
        s.private = s.untrusted = True
        ask = question or "Describe what is on this screen and what the user seems to be doing."
        try:
            data, media = self.app.phone.screenshot()
            return {"answer": self.app.brain.ask_about_file(data, media, ask)}
        except PhoneError:
            lines = self.app.phone.screen_text()          # screenshots need Android 11; the text still works
            words = "\n".join(str(x.get("text", "")) for x in lines)[:12000]
            return {"answer": self.app.brain.ask_about_file(words.encode(), "text/plain", ask)}

    @only("phone")
    @tool("Read the words on the phone's screen and which are buttons (tappable) or text boxes (editable). "
          "Use before tapping something you cannot see.")
    def phone_read_screen(self, s):
        s.private = s.untrusted = True
        return {"screen": self.app.phone.screen_text()}

    @only("phone")
    @tool("Tap a button or item on the phone's screen by the words shown on it, in whatever app is open.",
          ("text",), text=S)
    def phone_tap(self, s, text):
        return {"result": self.app.phone.tap(text)}

    @only("phone")
    @tool("Type words into the text box that is open on the phone's screen (replaces what is there unless "
          "append is true). Does not press Send; use phone_tap for that.", ("text",), text=S, append=B)
    def phone_type(self, s, text, append=False):
        return {"result": self.app.phone.type_text(text, bool(append))}

    @only("phone")
    @tool("Press a phone button: back, home, recents or notifications.", ("key",),
          key=choice("back", "home", "recents", "notifications"))
    def phone_press(self, s, key):
        return {"result": self.app.phone.press(key)}

    @only("phone")
    @tool("Scroll the page on the phone's screen up or down.", direction=choice("down", "up"))
    def phone_scroll(self, s, direction="down"):
        return {"result": self.app.phone.scroll(direction)}

    @only("phone")
    @tool("Post a finished Studio video to YouTube. Opens it in the YouTube app on the phone, ready to "
          "upload; the person taps Upload. Use when the user says to post or upload a video to YouTube. "
          "Give video_id, or leave it empty for the newest finished video.",
          video_id=N, title=S, caption=S)
    def post_video_youtube(self, s, video_id=None, title="", caption=""):
        self._may_send(s)
        store = self.app.store
        row = (store.one("SELECT id,topic,file,status FROM videos WHERE id=?", (int(video_id),)) if video_id
               else store.one("SELECT id,topic,file,status FROM videos WHERE status='ready' ORDER BY id DESC LIMIT 1"))
        if not row:
            raise ValueError("I don't have a finished video yet. Ask me to make one first.")
        if row["status"] != "ready" or not row["file"]:
            raise ValueError("That video isn't finished yet. Try again when it shows as ready in the Studio.")
        name = (title or row["topic"] or "My video").strip()[:100]
        result = self.app.phone.share_video(f"/videos/{row['file']}", name, (caption or "").strip())
        self.app.log_outgoing("youtube", name, "video opened for upload")
        return {"video": name, **result}

    @only("phone")
    @tool("Open a web link on the phone.", ("url",), url=S)
    def phone_open_link(self, s, url):
        if s.private or s.untrusted:
            raise ValueError(GUARD)
        return self.app.phone.open_url(url)

    @only("phone")
    @tool("Call a saved contact by phone. Only when the user asks.", ("contact",), contact=S)
    def phone_call(self, s, contact):
        self._may_send(s)
        person = self._contact(s, contact)
        if not person["phone"]:
            raise ValueError(f"I don't have a phone number for {person['name']}.")
        result = self.app.phone.call(person["phone"])
        self.app.log_outgoing("call", person["name"], "phone call")
        return {"to": person["name"], **result}

    @only("phone")
    @tool("Send a normal text message (SMS) to a saved contact.", ("contact", "message"),
          contact=S, message=S)
    def phone_send_sms(self, s, contact, message):
        self._may_send(s)
        person = self._contact(s, contact)
        if not person["phone"]:
            raise ValueError(f"I don't have a phone number for {person['name']}.")
        text = (message or "").strip()[:1000]
        if not text:
            raise ValueError("What should the message say?")
        result = self.app.phone.sms(person["phone"], text)
        self.app.log_outgoing("sms", person["name"], text)
        return {"to": person["name"], **result}

    @only("phone")
    @tool("Battery level and charging state of the phone.")
    def phone_battery(self, s):
        return self.app.phone.battery()

    @only("phone")
    @tool("Where the phone is right now (latitude and longitude).")
    def phone_location(self, s):
        s.private = True
        return self.app.phone.location()

    @only("phone")
    @tool("Switch the phone flashlight on or off.", ("on",), on=B)
    def phone_flashlight(self, s, on):
        return self.app.phone.torch(bool(on))

    @only("phone")
    @tool("Set the phone's media volume from 0 to 15.", ("level",), level=N)
    def phone_volume(self, s, level):
        return self.app.phone.volume(int(level))

    @only("phone")
    @tool("Show a notification on the phone.", ("title", "text"), title=S, text=S)
    def phone_notify(self, s, title, text):
        return self.app.phone.notify(title, text)

    @only("phone")
    @tool("Read the phone clipboard, or copy text to it (action read or copy).", ("action",),
          action=choice("read", "copy"), text=S)
    def phone_clipboard(self, s, action, text=None):
        if action == "copy":
            return self.app.phone.clipboard(text or "")
        s.untrusted = True
        return self.app.phone.clipboard()

    @only("phone")
    @tool("Take a photo with the phone camera and answer a question about it.",
          question=S, front={**B, "description": "use the selfie camera"})
    def phone_take_photo(self, s, question="Describe what you see.", front=False):
        s.private = s.untrusted = True
        data, media = self.app.phone.photo(bool(front))
        return {"answer": self.app.brain.ask_about_file(data, media, question)}

    @only("phone")
    @tool("Copy the phone's address book into Clark's contacts so names can be found.")
    def phone_import_contacts(self, s):
        return {"imported": self.app.sync_phone_contacts()}

    @only("phone")
    @tool("Set an alarm on the phone for a clock time (24-hour hour and minute).", ("hour", "minute"),
          hour=N, minute=N, label=S)
    def phone_set_alarm(self, s, hour, minute, label=""):
        return self.app.phone.alarm(int(hour), int(minute), label or "")

    @only("phone")
    @tool("Open directions or a search in the phone's maps app for a place.", ("place",), place=S)
    def phone_navigate(self, s, place):
        if s.private or s.untrusted:
            raise ValueError(GUARD)
        return self.app.phone.navigate(place)
