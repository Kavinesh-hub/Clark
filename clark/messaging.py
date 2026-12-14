"""Contacts, e-mail and WhatsApp links. Clark only writes to people saved in his contact list."""
from __future__ import annotations

import re
import smtplib
import ssl
import urllib.parse
from email.message import EmailMessage

from .store import Store, stamp

_EMAIL = re.compile(r"[^@\s,;<>\"']+@[^@\s,;<>\"']+\.[A-Za-z]{2,}")
OWNER_WORDS = {"me", "myself", "my email", "my mail", "my number", "boss", "i"}


class ContactError(ValueError):
    pass


def normalise_phone(number: str, country: str = "91") -> str:
    """Digits with the country code, e.g. '098765 43210' -> '919876543210'."""
    raw = (number or "").strip()
    digits = re.sub(r"\D", "", raw)
    if raw.startswith("+"):
        pass
    elif raw.startswith("00"):
        digits = digits[2:]
    elif digits.startswith("0"):
        digits = country + digits.lstrip("0")
    elif len(digits) == 10:
        digits = country + digits
    if not 8 <= len(digits) <= 15:
        raise ContactError("That phone number doesn't look right. Include the country code if it isn't local.")
    return digits


def valid_email(address: str) -> str:
    address = (address or "").strip()
    if not _EMAIL.fullmatch(address):
        raise ContactError(f"'{address}' isn't an email address.")
    return address


class Contacts:
    def __init__(self, store: Store, country: str = "91"):
        self.store, self.country = store, country

    def list(self) -> list[dict]:
        return self.store.query("SELECT id,name,phone,email FROM contacts ORDER BY name COLLATE NOCASE")

    def save(self, name: str, phone: str = "", email: str = "") -> dict:
        name = " ".join((name or "").split())[:60]
        if not name:
            raise ContactError("Whose contact is it? Give a name.")
        if name.lower() in OWNER_WORDS:
            raise ContactError("That name is reserved for you.")
        if not phone and not email:
            raise ContactError("Give a phone number, an email address, or both.")
        phone = normalise_phone(phone, self.country) if phone else ""
        email = valid_email(email) if email else ""
        old = self.store.one("SELECT * FROM contacts WHERE name=? COLLATE NOCASE", (name,))
        if old:
            self.store.execute("UPDATE contacts SET phone=?, email=? WHERE id=?",
                               (phone or old["phone"], email or old["email"], old["id"]))
            return {"id": old["id"], "name": old["name"], "phone": phone or old["phone"],
                    "email": email or old["email"]}
        new = self.store.insert("INSERT INTO contacts(name,phone,email,created) VALUES(?,?,?,?)",
                                (name, phone, email, stamp()))
        return {"id": new, "name": name, "phone": phone, "email": email}

    def delete(self, contact: str) -> dict:
        found = self.find(contact)
        self.store.execute("DELETE FROM contacts WHERE id=?", (found["id"],))
        return {"deleted": found["name"]}

    def find(self, who: str) -> dict:
        """One saved contact by name (exact, then start of name, then part of name)."""
        who = " ".join((who or "").split())
        if not who:
            raise ContactError("Who should I contact?")
        rows = self.list()
        for test in (lambda n: n.lower() == who.lower(), lambda n: n.lower().startswith(who.lower()),
                     lambda n: who.lower() in n.lower()):
            hits = [r for r in rows if test(r["name"])]
            if len(hits) == 1:
                return hits[0]
            if len(hits) > 1:
                raise ContactError("Which one: " + ", ".join(h["name"] for h in hits) + "?")
        raise ContactError(f"I don't have {who} in my contacts. Tell me their number or email "
                           "and I'll save it (for example: save Ravi, 98765 43210).")


def whatsapp_links(phone: str, text: str) -> dict:
    quoted = urllib.parse.quote(text or "", safe="")
    return {"app": f"whatsapp://send?phone={phone}&text={quoted}",
            "web": f"https://web.whatsapp.com/send?phone={phone}&text={quoted}",
            "wa_me": f"https://wa.me/{phone}?text={quoted}"}


class Mailer:
    """Sends real e-mail through the user's own account (Gmail needs an app password)."""

    def __init__(self, settings, smtp_ssl=smtplib.SMTP_SSL):
        self.settings, self._smtp_ssl = settings, smtp_ssl

    @property
    def ready(self) -> bool:
        return bool(self.settings.email_address and self.settings.email_password)

    def send(self, to: str, subject: str, body: str) -> dict:
        if not self.ready:
            raise ContactError("My email isn't set up yet. Open Settings and add your email address "
                               "and its app password (for Gmail: myaccount.google.com/apppasswords).")
        to = valid_email(to)
        subject = " ".join((subject or "").split())[:200] or "(no subject)"
        body = (body or "").strip()
        if not body:
            raise ContactError("What should the email say?")
        message = EmailMessage()
        message["From"], message["To"], message["Subject"] = self.settings.email_address, to, subject
        message.set_content(body[:20000])
        try:
            with self._smtp_ssl(self.settings.smtp_host, self.settings.smtp_port, timeout=30,
                                context=ssl.create_default_context()) as server:
                server.login(self.settings.email_address, self.settings.email_password)
                server.send_message(message)
        except smtplib.SMTPAuthenticationError:
            raise ContactError("The email server refused the login. For Gmail use an app password, "
                               "not your normal password.") from None
        except (smtplib.SMTPException, OSError) as error:
            raise ContactError(f"I couldn't send the email: {error}") from None
        return {"sent_to": to, "subject": subject}
