# Clark for a phone (for Kavinesh)

Clark on a phone is a personal assistant that answers questions, plans diets from food photos, keeps
routines and reminders, follows markets, and works the phone for you: opens apps, calls, texts, emails,
opens WhatsApp chats with the message typed, reads the contacts, takes photos, finds the phone's
location, controls the flashlight and volume, and reads files in the phone's storage.

Give the client his own free Gemini key. Nothing is shared between clients.

## Option A: Android, full phone control (recommended)

This runs Clark inside Termux, an Android app that gives Python and phone commands.

1. Install these from **F-Droid** (f-droid.org), not the Play Store, and all from the same place:
   Termux, **Termux:API** (needed), Termux:Boot (optional, starts Clark when the phone starts),
   Termux:Widget (optional, a home-screen button).
2. Copy `clark-phone.zip` to the phone's Download folder.
3. Open Termux and run:

       pkg install -y unzip
       termux-setup-storage
       unzip ~/storage/downloads/clark-phone.zip -d ~
       cd ~/clark
       bash install_termux.sh
       python serve.py

4. Chrome opens Clark. In Chrome's menu choose **Add to Home screen**: that is the Clark app icon.
5. Open the last tab (**Files, keys and memory**) and paste the free Gemini key
   (aistudio.google.com/apikey). Add the email address and app password there if Clark should send email.
6. Android Settings > Apps > Termux:API > Permissions: allow Contacts, Phone, SMS, Location, Camera,
   Microphone, Notifications. Allow only what the client wants Clark to use.
7. Android Settings > Apps > Termux > Battery > **Unrestricted**, so Android keeps Clark alive.

Try: "open YouTube and search lofi music", "call Mom", "WhatsApp Ravi that I'll be late",
"email priya that the report is ready", "what's my battery", "turn on the flashlight",
"take a photo and tell me what you see", "plan my whole day diet".

### What Clark can and cannot do on Android
| Works | How |
| --- | --- |
| Open any app, open links, search in YouTube and similar | Android app launch and links |
| Call and send SMS | only to saved contacts (it can copy the phone's address book) |
| WhatsApp | opens the chat with the message typed; **the client taps the green send button** |
| Email | really sends, from the client's own account (Gmail app password) |
| Camera, location, battery, flashlight, volume, clipboard, notifications | Termux:API |
| Files | the phone's Download, Documents, Pictures, DCIM, Movies and Music folders |
| Reminders and market updates | arrive as phone notifications and are spoken |

Not possible this way: pressing buttons or reading text inside other apps (for example tapping WhatsApp's
send button, or reading a chat). Android only allows that to a native app with the Accessibility
permission. That is a separate Android Studio project. iPhones do not allow this kind of control at all.

## Option B: any phone, including iPhone (a hosted Clark)

This is a website the client installs like an app. It answers, plans diets from photos, keeps routines,
reminders and contacts, and sends email. It cannot touch the phone itself (no calls, apps or files).

1. Put the `clark` folder in a private GitHub repository.
2. On a host such as Render, Railway or Fly.io create a "Docker" web service from that repository.
3. Set these environment variables: `CLARK_ACCESS_CODE` (a long secret code you give the client) and
   `GEMINI_API_KEY` (his own free key). Attach a small persistent disk at `/data`, or his routines,
   contacts and diet log are lost whenever the service restarts.
4. The client opens the address, enters the access code, then uses Share > **Add to Home Screen**.

Reminders in this option appear only while the app is open (there are no push notifications yet).

## Safety, in plain words
- The client installs it and allows every permission himself. Nothing runs hidden.
- Clark calls, texts, emails or WhatsApps **only saved contacts**, and never in the same request where it
  just read a web page, a file, a photo or the screen (that text could be trying to trick it).
- Every message Clark sends is written in the "Sent by Clark" list on the last tab.
- To remove everything: uninstall Termux (Option A) or delete the hosted service (Option B).
- Keys are stored on the phone (or the server), never shown again, never sent anywhere except Google
  (Gemini) and, for email, the client's own mail server.

## Troubleshooting
- "termux-... is missing": run `pkg install termux-api` and install the Termux:API app.
- A command does nothing: allow that permission in Termux:API settings and try again.
- Clark stops when the screen is off: set Termux battery to Unrestricted; run `termux-wake-lock`.
- Gemini says the free limit is used: wait a minute; the daily allowance resets at midnight Pacific time.
