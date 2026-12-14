# Clark as a real Android app (for Kavinesh)

The client installs one app, taps it, and Clark opens. No Termux, no typing commands.

How it works: Clark's brain runs on a small online server. The Android app shows Clark and carries out
the phone actions Clark asks for (open apps, call, SMS, WhatsApp chat, contacts, location, flashlight,
camera, alarms, maps, notifications, clipboard, volume, talking and listening).

## Step 1 - put Clark online (once, by you)

Use any host that runs a Dockerfile (Render, Railway, Fly.io). Upload this folder (or a GitHub repo of it) and set:

    CLARK_MODE=phone
    CLARK_PHONE=remote
    CLARK_HOST=0.0.0.0
    CLARK_ACCESS_CODE=<a secret code you choose and tell only Kavinesh>
    GEMINI_API_KEY=<your Gemini key>
    CLARK_DATA_DIR=/data

Add a persistent disk mounted at /data, or his contacts, notes and reminders disappear on every restart.
Note the address you get, for example https://clark-kavinesh.onrender.com

## Step 2 - build the app (free, automatic)

1. Create a GitHub repository and upload everything in this folder (keep the .github folder).
2. Open the Actions tab, choose "Build the Clark app", press Run workflow, type the server address from step 1.
3. After a few minutes open the finished run and download "Clark-app". Inside is app-debug.apk.

## Step 3 - install on Kavinesh's phone

1. Send him app-debug.apk.
2. He opens it and allows "Install unknown apps" for the app he opened it from.
3. He opens Clark, types the access code once, and allows the permissions it asks for (microphone, contacts, phone, SMS, location).

## What Kavinesh sees

- Inside the app: the Clark ball stays fixed at the top of the page, with eyes that move.
- Outside the app: a small draggable Clark ball floats over his other apps. Drag it anywhere. Tap it once and speak: Clark listens, does the work on the phone (open apps, call, message, alarms, maps...) and answers out loud, without opening the app. Press and hold the ball to open the full app. The first time, Android asks him to allow the microphone and "Display over other apps" - he must allow both.
- Voice: Clark talks and listens with the phone's own voice. No LiveKit key is needed or asked for on the phone (LiveKit is only an option in the Windows app).
- Videos, default style: two animated cartoon characters (a man and a woman) take turns speaking, gesture with a hand, blink and nod, on a drawn background that matches the place he types in the "Place or background" box (office, street, beach, park, classroom, night city). If he describes a place and Gemini picture access is available, Clark tries to draw that exact background first. The characters are simple cartoons, not realistic faces.
- Videos, other style ("AI pictures"): each scene is a picture drawn by Gemini from the client's own order (characters, background, style - he types it in the "Characters and background" box or says it), with slow camera moves, captions and voice. The people in the pictures do not walk or talk; only the camera moves. This needs Gemini's picture model on your key (it may need billing or have a daily limit); if a picture can't be drawn, that scene shows the cartoon presenter and a note says why.
- Cartoon presenter option: an animated cartoon presenter (a man or a woman, chosen in Video studio, or say "with a woman presenter"): blinking, looking around, swaying, with a mouth that moves with the voice-over. The Clark ball is also available as a presenter. Say "make a video about ..." or use Video studio, then Create video.
- Posting: after a video is ready, saying "post this video on YouTube" saves it on the phone and opens it in the YouTube app, ready to upload. He taps Upload. (Fully automatic posting needs a Google developer account and YouTube API approval, which is not set up.)
- Videos: The server makes them (captions plus a robotic voice-over from espeak) and the file appears on the page to play or Download (it saves to the phone's Downloads). Free hosting is slow, so keep videos short (30 seconds).

## Turning on the full-phone switches (once, on his phone)

For Clark to open his files and folders, and to see the screen and tap or type in other apps, the app asks him to turn on two switches in Settings: **All files access** and **Accessibility** (the Clark app's "Allow files and screen access" button reopens the question any time). On a phone that blocks apps from outside the Play Store, he may first need Settings, Apps, Clark, the three dots, **Allow restricted settings**.

- Say "Hey Clark" at any time (the ball listens by itself; a notification button turns that off). Clark answers in a card beside the ball.
- Say "open Zerodha" or any other installed app by name, "find my Aadhaar PDF", "open the Download folder", "read my screen", "tap Send".

## What it cannot do (honest limits)

- It was written without being able to compile or run on a real phone here. The first GitHub build may fail with a small error; send me the error text and it will be fixed.
- WhatsApp: Clark opens the chat with the message typed, and Kavinesh taps send. Android does not allow silent WhatsApp sending.
- Pressing buttons or reading text inside other apps needs an Accessibility service, which is not built.
- Clark cannot unlock the phone. Every request to unlock is refused.
- Android only. An iPhone cannot be controlled this way (it can open the hosted page in Safari with reduced abilities).
- The app only works while it is open, so reminders are spoken only when it is on screen.
- Messages and calls go only to saved contacts, and never right after Clark has read a web page, file or photo.
- Debug apps are not on the Play Store. Kavinesh may see a "Play Protect" warning; choose "Install anyway".
