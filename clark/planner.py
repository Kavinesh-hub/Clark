"""Daily routines (with streaks) and reminders."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from .store import Store, stamp

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
REPEATS = ["none", "daily", "weekdays", "weekly"]


def parse_days(value) -> list[str]:
    if value in (None, "", [], "daily", "everyday", "every day", "all"):
        return list(DAYS)
    if isinstance(value, str):
        text = value.strip().lower()
        if text == "weekdays":
            return DAYS[:5]
        if text in ("weekend", "weekends"):
            return DAYS[5:]
        value = [part for part in re.split(r"[,\s/]+", text) if part and part != "and"]
    picked = []
    for item in value:
        short = str(item).strip().lower()[:3]
        if short not in DAYS:
            raise ValueError(f"I don't understand the day '{item}'.")
        picked.append(short)
    return [d for d in DAYS if d in picked] or list(DAYS)


def parse_clock(value: str) -> str:
    """Turn '7', '7:30 pm', '19:30' or '7pm' into 'HH:MM'."""
    text = str(value).strip().lower().replace(".", "")
    match = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", text)
    if not match:
        raise ValueError(f"I don't understand the time '{value}'. Try 18:30 or 6:30 pm.")
    hour, minute, half = int(match[1]), int(match[2] or 0), match[3]
    if half:
        if not 1 <= hour <= 12:
            raise ValueError(f"'{value}' is not a valid time.")
        hour = hour % 12 + (12 if half == "pm" else 0)
    if hour > 23 or minute > 59:
        raise ValueError(f"'{value}' is not a valid time.")
    return f"{hour:02d}:{minute:02d}"


def parse_when(value: str, now: datetime) -> datetime:
    """Accepts '2026-12-01T18:00', '18:00', '6 pm' or 'tomorrow 9am'."""
    text = str(value).strip()
    try:
        if re.match(r"\d{4}-\d{2}-\d{2}", text):
            moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
            if moment.tzinfo:
                moment = moment.astimezone().replace(tzinfo=None)
            return moment
    except ValueError:
        raise ValueError(f"I don't understand the date '{value}'.") from None
    lowered = text.lower()
    tomorrow = lowered.startswith("tomorrow")
    lowered = re.sub(r"^(today|tomorrow)\s*(at\s+)?", "", lowered)
    hour, minute = map(int, parse_clock(lowered).split(":"))
    moment = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if tomorrow or (moment <= now and not text.lower().startswith("today")):
        moment += timedelta(days=1)
    return moment


class Planner:
    def __init__(self, store: Store, now=datetime.now):
        self.store = store
        self.now = now

    # ---------- routines ----------
    def add_routine(self, name: str, time: str | None = None, days=None) -> dict:
        name = (name or "").strip()
        if not name:
            raise ValueError("The routine needs a name.")
        clock = parse_clock(time) if time else None
        day_list = parse_days(days)
        now = self.now()
        # If today's time has already passed, start reminding from the next occurrence.
        last_nudge = None
        if clock and clock <= now.strftime("%H:%M"):
            last_nudge = now.date().isoformat()
        rid = self.store.insert(
            "INSERT INTO routines(name,time,days,created,last_nudge) VALUES(?,?,?,?,?)",
            (name, clock, ",".join(day_list), stamp(now), last_nudge),
        )
        return {"id": rid, "name": name, "time": clock, "days": day_list}

    def routines(self) -> list[dict]:
        rows = self.store.query("SELECT * FROM routines ORDER BY time IS NULL, time, id")
        for row in rows:
            row["days"] = row["days"].split(",")
        return rows

    def _done_days(self, routine_id: int) -> set[str]:
        rows = self.store.query("SELECT day FROM routine_done WHERE routine_id=?", (routine_id,))
        return {r["day"] for r in rows}

    def streak(self, routine: dict) -> int:
        done = self._done_days(routine["id"])
        today = self.now().date()
        start = date.fromisoformat(routine["created"][:10])
        day, count = today, 0
        while day >= start:
            if DAYS[day.weekday()] in routine["days"]:
                if day.isoformat() in done:
                    count += 1
                elif day != today:  # today still has time left
                    break
            day -= timedelta(days=1)
        return count

    def today(self) -> list[dict]:
        today = self.now().date()
        result = []
        for r in self.routines():
            if DAYS[today.weekday()] not in r["days"]:
                continue
            result.append({
                "id": r["id"], "name": r["name"], "time": r["time"],
                "done": today.isoformat() in self._done_days(r["id"]),
                "streak": self.streak(r),
            })
        return result

    def week(self) -> list[dict]:
        today = self.now().date()
        routines = [(r, self._done_days(r["id"])) for r in self.routines()]
        week = []
        for back in range(6, -1, -1):
            day = today - timedelta(days=back)
            planned = [
                done for r, done in routines
                if DAYS[day.weekday()] in r["days"] and r["created"][:10] <= day.isoformat()
            ]
            week.append({
                "day": day.isoformat(), "label": DAYS[day.weekday()].title(),
                "planned": len(planned),
                "done": sum(day.isoformat() in done for done in planned),
            })
        return week

    def _find(self, rows: list[dict], ref, field: str, kind: str) -> dict:
        text = str(ref).strip().lower()
        if text.isdigit():
            for row in rows:
                if row["id"] == int(text):
                    return row
        exact = [r for r in rows if r[field].lower() == text]
        matches = exact or [r for r in rows if text and text in r[field].lower()]
        if len(matches) == 1:
            return matches[0]
        names = ", ".join(f"{r['id']}: {r[field]}" for r in (matches or rows)) or "none"
        problem = "More than one matches" if matches else f"I can't find that {kind}"
        raise ValueError(f"{problem} '{ref}'. {kind.title()}s: {names}")

    def mark_routine(self, ref, done: bool = True) -> dict:
        routine = self._find(self.routines(), ref, "name", "routine")
        today = self.now().date().isoformat()
        if done:
            self.store.execute(
                "INSERT OR IGNORE INTO routine_done(routine_id,day) VALUES(?,?)",
                (routine["id"], today))
        else:
            self.store.execute(
                "DELETE FROM routine_done WHERE routine_id=? AND day=?", (routine["id"], today))
        return {"name": routine["name"], "done": done, "streak": self.streak(routine)}

    def delete_routine(self, ref) -> dict:
        routine = self._find(self.routines(), ref, "name", "routine")
        self.store.execute("DELETE FROM routines WHERE id=?", (routine["id"],))
        self.store.execute("DELETE FROM routine_done WHERE routine_id=?", (routine["id"],))
        return {"deleted": routine["name"]}

    # ---------- reminders ----------
    def add_reminder(self, text: str, at: str | None = None, in_minutes: float | None = None,
                     repeat: str = "none") -> dict:
        text = (text or "").strip()
        if not text:
            raise ValueError("What should I remind you about?")
        repeat = (repeat or "none").lower()
        if repeat not in REPEATS:
            raise ValueError(f"Repeat must be one of: {', '.join(REPEATS)}.")
        now = self.now()
        if in_minutes is not None:
            if not 0 < float(in_minutes) <= 60 * 24 * 366:
                raise ValueError("The number of minutes must be between 1 and one year.")
            due = now + timedelta(minutes=float(in_minutes))
        elif at:
            due = parse_when(at, now)
        else:
            raise ValueError("When should I remind you?")
        if due <= now:
            if repeat == "none":
                raise ValueError(f"{due:%d %b %H:%M} is already in the past.")
            due = self.next_due(due, repeat, now)
        rid = self.store.insert(
            "INSERT INTO reminders(text,due,repeat) VALUES(?,?,?)", (text, stamp(due), repeat))
        return {"id": rid, "text": text, "due": stamp(due), "repeat": repeat,
                "spoken_time": due.strftime("%A %d %B at %I:%M %p")}

    @staticmethod
    def next_due(due: datetime, repeat: str, now: datetime) -> datetime:
        step = timedelta(days=7 if repeat == "weekly" else 1)
        while due <= now or (repeat == "weekdays" and due.weekday() > 4):
            due += step
        return due

    def reminders(self) -> list[dict]:
        return self.store.query("SELECT * FROM reminders WHERE done=0 ORDER BY due")

    def delete_reminder(self, ref) -> dict:
        reminder = self._find(self.reminders(), ref, "text", "reminder")
        self.store.execute("DELETE FROM reminders WHERE id=?", (reminder["id"],))
        return {"deleted": reminder["text"]}

    # ---------- what is due right now ----------
    def collect_due(self) -> int:
        """Create notifications for everything due. Returns how many were created."""
        now, created = self.now(), 0
        for r in self.store.query(
                "SELECT * FROM reminders WHERE done=0 AND due<=?", (stamp(now),)):
            if r["repeat"] == "none":
                changed = self.store.execute(
                    "UPDATE reminders SET done=1 WHERE id=? AND done=0", (r["id"],))
            else:
                upcoming = self.next_due(datetime.fromisoformat(r["due"]), r["repeat"], now)
                changed = self.store.execute(
                    "UPDATE reminders SET due=? WHERE id=? AND due=?",
                    (stamp(upcoming), r["id"], r["due"]))
            if changed:
                self.store.notify("reminder", "Reminder", r["text"],
                                  f"Boss, reminder: {r['text']}", now)
                created += 1
        today = now.date().isoformat()
        for r in self.routines():
            if not r["time"] or DAYS[now.weekday()] not in r["days"] or r["last_nudge"] == today:
                continue
            hour, minute = map(int, r["time"].split(":"))
            late = now - now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if late < timedelta(0):
                continue
            self.store.execute("UPDATE routines SET last_nudge=? WHERE id=?", (today, r["id"]))
            # Skip silently if the app was off for more than an hour past the time.
            if late <= timedelta(hours=1) and today not in self._done_days(r["id"]):
                self.store.notify("routine", "Routine time", r["name"],
                                  f"Boss, it's time for {r['name']}.", now)
                created += 1
        return created
