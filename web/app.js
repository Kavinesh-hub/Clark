"use strict";
const $ = (selector) => document.querySelector(selector);
const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
// Inside the Clark Android app the phone itself listens and speaks (WebView has no browser speech).
const NATIVE = window.ClarkAndroid || null;
const CAN_LISTEN = Boolean(SpeechRec || NATIVE);
const WAKE = /(?:\b(?:hey|hi|hay|hello|ok|okay)[\s,.!-]*(?:clark|clarke|clerk|klark|clack|clock)\b|(?:हे|हेलो|हाय)\s*क्लार्क)[\s,.!?:-]*/i;
const IDLE_SECONDS = 60;
let status = { brain: false, voice: false, wake_reply: "Yes boss, how can I help you?" };

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key in node) node[key] = value;
    else node.setAttribute(key, value);
  }
  node.append(...children.filter((c) => c !== null && c !== undefined));
  return node;
}

async function api(path, body, method) {
  const options = { method: method || (body ? "POST" : "GET"), headers: {} };
  if (options.method !== "GET") {
    options.headers = { "Content-Type": "application/json", "X-Clark": "1" };
    options.body = JSON.stringify(body || {});
  }
  let response;
  try { response = await fetch(path, options); }
  catch { throw new Error("Clark isn't running. Start him again and reload this page."); }
  const data = await response.json().catch(() => ({}));
  if (response.status === 401 && data.error === "login") { showLogin(); throw new Error("Please enter your access code."); }
  if (!response.ok) throw new Error(data.error || `Request failed (${response.status})`);
  return data;
}

function showLogin() { $("#login").hidden = false; $("#login-form [name=code]").focus(); }

function toast(text, keep = false) {
  const box = el("div", { className: "toast" }, text);
  box.append(el("button", { textContent: "×", ariaLabel: "Dismiss", onclick: () => box.remove() }));
  $("#toasts").append(box);
  if (!keep) setTimeout(() => box.remove(), 9000);
}
const guard = (work) => async (...args) => {
  try { await work(...args); } catch (error) { toast(error.message); }
};

/* ---------- conversation ---------- */
const bubbles = new Map();
let lastFailed = false;
function bubble(who, text, id) {
  let node = id && bubbles.get(id);
  if (!node) {
    node = el("div", { className: `bubble ${who}` });
    $("#log").append(node);
    if (id) bubbles.set(id, node);
  }
  node.textContent = text;
  $("#log").scrollTop = $("#log").scrollHeight;
  return node;
}

let viewerLoading = null;
function loadViewer() {
  if (window.ClarkViewer) return Promise.resolve();
  viewerLoading ||= new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = "/viewer.js";
    script.onload = resolve;
    script.onerror = () => { viewerLoading = null; reject(new Error("The 3D viewer did not load.")); };
    document.head.append(script);
  });
  return viewerLoading;
}

function showMedia(node, item) {
  if (!/^\/creations\/[\w.-]+$/.test(item.url || "")) return;
  const save = el("a", { href: item.url, download: item.url.split("/").pop(), textContent: item.kind === "model" ? "Download 3D model (.glb)" : "Download picture" });
  if (item.kind === "image") {
    node.append(el("img", { src: item.url, alt: item.title || "Picture", className: "creation" }), save);
    return;
  }
  const holder = el("div", { className: "creation model", textContent: "Loading 3D model…" });
  node.append(holder, el("em", { textContent: "Drag to turn it, pinch or scroll to zoom." }), save);
  loadViewer().then(() => { holder.textContent = ""; window.ClarkViewer.show(holder, item.url); })
    .catch(error => { holder.textContent = error.message; });
}

async function ask(message) {
  bubble("me", message);
  setState("thinking", "Thinking…");
  try {
    const result = await api("/api/chat", { message });
    const node = bubble("clark", result.reply);
    if (result.actions?.length) node.append(el("em", { textContent: "Used: " + result.actions.join(", ") }));
    for (const source of result.sources || []) {
      if (/^https?:\/\//.test(source.url)) node.append(el("a", { href: source.url, target: "_blank", rel: "noopener noreferrer", textContent: source.title }));
    }
    for (const item of result.media || []) showMedia(node, item);
    $("#log").scrollTop = $("#log").scrollHeight;
    lastFailed = false;
    refreshAll();
    return result.reply;
  } catch (error) {
    const node = bubble("clark", error.message);
    node.classList.add("error");
    lastFailed = true;
    return error.message;
  } finally {
    if (voice.mode === "off") restState();
  }
}

/* ---------- status line ---------- */
function setState(state, label) {
  $("#state").dataset.state = state;
  if (label !== undefined) $("#state").textContent = label;
}
function restState() {
  if (wake.on) setState("standby", "Listening for “Hey Clark”");
  else setState("idle", "Tap Talk to speak, or type below");
}

/* ---------- speaking with the browser ---------- */
function speak(text) {
  if (NATIVE) {
    return new Promise((resolve) => {
      const clean = text.replace(/[*#_`>]/g, "").slice(0, 1200);
      const timer = setTimeout(done, 4000 + clean.length * 90);
      function done() { clearTimeout(timer); window.onNativeSpoken = null; resolve(); }
      window.onNativeSpoken = done;
      NATIVE.speak(clean);
    });
  }
  return new Promise((resolve) => {
    if (!window.speechSynthesis) { toast("This browser can't speak. Use Google Chrome or Microsoft Edge.", true); return resolve(); }
    const utterance = new SpeechSynthesisUtterance(text.replace(/[*#_`>]/g, "").slice(0, 1200));
    const voices = speechSynthesis.getVoices();
    utterance.voice = voices.find((v) => /Ravi|Prabhat|Google UK English Male|David|Daniel|Rishi/i.test(v.name))
      || voices.find((v) => v.lang === "en-IN") || null;
    utterance.rate = 1.03;
    // Some browsers never report the end, so a timer backs it up.
    const timer = setTimeout(done, 4000 + utterance.text.length * 90);
    function done() { clearTimeout(timer); resolve(); }
    utterance.onend = done;
    utterance.onerror = (event) => {
      if (event.error && !/canceled|interrupted/.test(event.error)) {
        toast(event.error === "not-allowed" ? "The browser blocked the voice. Tap anywhere on the page, then try again."
          : `The voice failed (${event.error}). Check the volume and the device's text-to-speech settings.`, true);
      }
      done();
    };
    speechSynthesis.cancel();
    speechSynthesis.speak(utterance);
  });
}

/* ---------- "Hey Clark" standby ---------- */
const wake = { on: false, recognizer: null, timer: null };
function saved(key, value) {
  try {
    if (value === undefined) return localStorage.getItem(key);
    localStorage.setItem(key, value);
  } catch { /* private window */ }
  return null;
}
function stopStandby() {
  clearTimeout(wake.timer);
  const recognizer = wake.recognizer;
  wake.recognizer = null;
  if (recognizer) { recognizer.onend = null; recognizer.onresult = null; recognizer.abort(); }
}
function startStandby() {
  stopStandby();
  if (!wake.on || voice.mode !== "off") return;
  restState();
  const recognizer = new SpeechRec();
  Object.assign(recognizer, { lang: "en-IN", continuous: true, interimResults: true });
  let pending = null;
  const fire = (text) => {
    clearTimeout(pending);
    if (wake.recognizer !== recognizer) return;  // standby was switched off meanwhile
    const match = text.match(WAKE);
    activate(match ? text.slice(match.index + match[0].length).trim() : "");
  };
  recognizer.onresult = (event) => {
    for (let i = event.resultIndex; i < event.results.length; i++) {
      const result = event.results[i];
      const text = result[0].transcript;
      const match = text.match(WAKE);
      if (!match) continue;
      clearTimeout(pending);
      if (result.isFinal) return fire(text);
      // Don't wait for the sentence to end: a bare "Hey Clark" answers after a short pause,
      // while "Hey Clark, open YouTube" gets a little longer so the command isn't cut off.
      const rest = text.slice(match.index + match[0].length).trim();
      pending = setTimeout(() => fire(text), rest ? 2500 : 800);
      return;
    }
  };
  recognizer.onerror = (event) => {
    if (["not-allowed", "service-not-allowed", "audio-capture"].includes(event.error)) {
      setWake(false);
      toast("I can't use the microphone. Allow it in the browser's address bar, then turn “Hey Clark” on again.", true);
    }
  };
  recognizer.onend = () => { wake.timer = setTimeout(startStandby, 400); };
  wake.recognizer = recognizer;
  try { recognizer.start(); } catch { wake.timer = setTimeout(startStandby, 1500); }
}
function setWake(on) {
  if (on && (!SpeechRec || NATIVE)) { toast("“Hey Clark” needs Google Chrome or Microsoft Edge.", true); return; }
  wake.on = on;
  saved("clark-wake", on ? "1" : "0");
  $("#wake").setAttribute("aria-pressed", String(on));
  $("#wake").textContent = `“Hey Clark”: ${on ? "on" : "off"}`;
  if (on) startStandby(); else { stopStandby(); if (voice.mode === "off") restState(); }
}

/* ---------- conversations ---------- */
const voice = { mode: "off", room: null, recognizer: null, idle: null, last: 0, run: 0 };

async function activate(command = "") {
  if (voice.mode !== "off") return;
  voice.mode = "starting";
  const run = ++voice.run;
  stopStandby();
  $("#talk").textContent = "Stop";
  // Answer at once in the browser; LiveKit connects while the greeting plays.
  let greeting = Promise.resolve();
  const greeted = !command;
  if (greeted) {
    bubble("clark", status.wake_reply);
    setState("speaking", status.wake_reply);
    greeting = speak(status.wake_reply);
  }
  if (status.voice && window.LivekitClient) {
    try { return await startLiveKit(command, run, greeted, greeting); }
    catch (error) {
      if (run !== voice.run) return;
      await closeRoom();
      toast(`LiveKit voice isn't available (${error.message}). Using the browser's voice.`);
    }
  }
  await greeting;
  await browserConversation(command, run, greeted);
}

async function stopVoice() {
  voice.run++;
  clearInterval(voice.idle);
  window.speechSynthesis?.cancel();
  voice.recognizer?.abort();
  if (NATIVE) { NATIVE.stopSpeaking(); NATIVE.stopListening(); }
  await closeRoom();
  voice.mode = "off";
  $("#talk").textContent = "Talk to Clark";
  $("#sound").hidden = true;
  if (wake.on) startStandby(); else restState();
}

function listenOnce(waitMs) {
  if (NATIVE) {
    return new Promise((resolve) => {
      const timer = setTimeout(() => finish(""), waitMs + 6000);
      function finish(text) { clearTimeout(timer); window.onNativeSpeech = window.onNativeSpeechError = null; resolve(text); }
      window.onNativeSpeech = (text) => { $("#state").textContent = text; finish((text || "").trim()); };
      window.onNativeSpeechError = (message) => { if (message) toast(message); finish(""); };
      NATIVE.listen();
    });
  }
  return new Promise((resolve) => {
    const recognizer = new SpeechRec();
    Object.assign(recognizer, { lang: "en-IN", interimResults: true, continuous: false });
    let finished = "";
    const timer = setTimeout(() => recognizer.stop(), waitMs);
    recognizer.onresult = (event) => {
      clearTimeout(timer);  // speech has started, let the sentence finish
      let partial = "";
      finished = "";
      for (const result of event.results) {
        if (result.isFinal) finished += result[0].transcript;
        else partial += result[0].transcript;
      }
      $("#state").textContent = finished || partial;
    };
    recognizer.onerror = () => {};
    recognizer.onend = () => { clearTimeout(timer); resolve(finished.trim()); };
    voice.recognizer = recognizer;
    try { recognizer.start(); } catch { resolve(""); }
  });
}

async function browserConversation(command, run, greeted = false) {
  if (!CAN_LISTEN) {
    toast("Talking needs Google Chrome or Microsoft Edge. You can still type.", true);
    return stopVoice();
  }
  voice.mode = "browser";
  if (!command && !greeted) {
    bubble("clark", status.wake_reply);
    setState("speaking", status.wake_reply);
    await speak(status.wake_reply);
  }
  while (run === voice.run) {
    if (!command) {
      setState("listening", "I'm listening…");
      command = await listenOnce(9000);
    }
    if (run !== voice.run) return;
    if (!command || /^(stop|bye|goodbye|that's all|thank you clark|go to sleep)[.!]?$/i.test(command)) break;
    const reply = await ask(command);
    command = "";
    if (run !== voice.run) return;
    setState("speaking", "Speaking…");
    await speak(reply);
  }
  if (run === voice.run) await stopVoice();
}

/* ---------- LiveKit voice ---------- */
async function startLiveKit(command, run, greeted = false, greeting = Promise.resolve()) {
  const { Room, RoomEvent } = window.LivekitClient;
  setState("thinking", "Connecting…");
  const access = await api("/api/voice/token", { greeted });
  const room = new Room({ adaptiveStream: true, dynacast: true });
  voice.room = room;
  voice.last = Date.now();
  room.on(RoomEvent.TrackSubscribed, (track) => {
    if (track.kind !== "audio") return;
    const audio = track.attach();
    audio.className = "agent-audio";
    document.body.append(audio);
  });
  room.on(RoomEvent.TrackUnsubscribed, (track) => track.detach().forEach((node) => node.remove()));
  room.on(RoomEvent.AudioPlaybackStatusChanged, () => { $("#sound").hidden = room.canPlaybackAudio; });
  room.on(RoomEvent.ParticipantAttributesChanged, (changed) => {
    const state = changed["lk.agent.state"];
    if (!state) return;
    voice.last = Date.now();
    const labels = { listening: "I'm listening…", thinking: "Thinking…", speaking: "Speaking…" };
    if (labels[state]) setState(state, labels[state]);
    if (state !== "speaking") refreshAll();
  });
  room.on(RoomEvent.Disconnected, () => { if (voice.room === room) stopVoice(); });
  room.registerTextStreamHandler("lk.transcription", async (reader, participant) => {
    const id = reader.info.attributes?.["lk.segment_id"] || reader.info.id;
    const who = participant.identity === room.localParticipant.identity ? "me" : "clark";
    let text = "";
    for await (const chunk of reader) {
      text += chunk;
      voice.last = Date.now();
      if (text.trim()) bubble(who, text, id);
    }
  });
  await room.connect(access.url, access.token);
  if (run !== voice.run) return room.disconnect();
  await greeting;  // don't listen while the greeting is still playing
  if (run !== voice.run) return;
  await room.localParticipant.setMicrophoneEnabled(true);
  // Wait for the Python voice agent to join.
  const deadline = Date.now() + 12000;
  while (room.remoteParticipants.size === 0) {
    if (Date.now() > deadline) throw new Error("the voice agent did not join");
    await new Promise((resolve) => setTimeout(resolve, 250));
    if (run !== voice.run) return;
  }
  voice.mode = "live";
  $("#sound").hidden = room.canPlaybackAudio;
  setState("listening", "Connected");
  if (command) await sendToAgent(command);
  voice.idle = setInterval(() => {
    const busy = ["speaking", "thinking"].includes($("#state").dataset.state) || room.localParticipant.isSpeaking;
    if (busy) voice.last = Date.now();
    else if (Date.now() - voice.last > IDLE_SECONDS * 1000) stopVoice();  // back to standby
  }, 3000);
}
async function sendToAgent(text) {
  bubble("me", text);
  voice.last = Date.now();
  await voice.room.localParticipant.sendText(text, { topic: "lk.chat" });
}
async function closeRoom() {
  const room = voice.room;
  voice.room = null;
  clearInterval(voice.idle);
  if (room) await room.disconnect().catch(() => {});
  document.querySelectorAll(".agent-audio").forEach((node) => node.remove());
}

/* ---------- notifications ---------- */
let lastNote = null;
async function pollNotifications() {
  const first = lastNote === null;
  const { notifications } = await api("/api/notifications" + (first ? "" : `?after=${lastNote}`));
  if (first) lastNote = 0;
  for (const note of notifications) {
    lastNote = note.id;
    if (first) continue;
    toast(`${note.title}\n${note.body}`, note.kind === "reminder");
    if (window.Notification?.permission === "granted") new Notification(`Clark: ${note.title}`, { body: note.body });
    // The voice agent reads it during a LiveKit call; otherwise the browser does.
    if (voice.mode === "off" && !note.spoken_by) {
      const { claimed } = await api(`/api/notifications/${note.id}/claim`, {});
      if (claimed) {
        stopStandby();
        await speak(note.speech);
        startStandby();
      }
    }
    refreshAll();
  }
}

/* ---------- panels ---------- */
const nice = (iso) => new Date(iso).toLocaleString([], { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const empty = (list, text) => { if (!list.children.length) list.append(el("li", { className: "muted", textContent: text })); };
const remover = (path, after) => el("button", { textContent: "Delete", onclick: guard(async () => { await api(path, {}, "DELETE"); await after(); }) });

async function loadRoutines() {
  const data = await api("/api/routines");
  const list = $("#routines");
  const todayIds = new Set(data.today.map((r) => r.id));
  list.replaceChildren(...data.today.map((r) => el("li", { className: r.done ? "done" : "" },
    el("input", { type: "checkbox", checked: r.done, ariaLabel: `Done: ${r.name}`, onchange: guard(async (event) => { await api(`/api/routines/${r.id}/done`, { done: event.target.checked }); await loadRoutines(); }) }),
    el("span", { className: "grow", textContent: (r.time ? `${r.time} · ` : "") + r.name }),
    el("span", { className: "badge", textContent: r.streak ? `${r.streak} day streak` : "" }),
    remover(`/api/routines/${r.id}`, loadRoutines))),
  ...data.all.filter((r) => !todayIds.has(r.id)).map((r) => el("li", {},
    el("span", { className: "grow muted", textContent: `${r.name} (${r.days.join(", ")})` }),
    remover(`/api/routines/${r.id}`, loadRoutines))));
  empty(list, "No routines yet. Add one below or tell Clark.");
  const done = data.today.filter((r) => r.done).length;
  $("#progress").textContent = data.today.length ? `${done} of ${data.today.length} done today` : "";
  $("#week").replaceChildren(...data.week.map((d) => el("div", { title: `${d.done} of ${d.planned} done` },
    el("div", { className: "bar" }, el("i", { style: `height:${d.planned ? (100 * d.done) / d.planned : 0}%` })),
    d.label)));
}

async function loadReminders() {
  const { reminders } = await api("/api/reminders");
  const list = $("#reminders");
  list.replaceChildren(...reminders.map((r) => el("li", {},
    el("span", { className: "grow", textContent: r.text }),
    el("span", { className: "badge", textContent: nice(r.due) + (r.repeat === "none" ? "" : ` · ${r.repeat}`) }),
    remover(`/api/reminders/${r.id}`, loadReminders))));
  empty(list, "Nothing to remind you about.");
}

function spark(values, rising) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 100 34");
  svg.setAttribute("preserveAspectRatio", "none");
  const low = Math.min(...values), span = Math.max(...values) - low || 1;
  const line = document.createElementNS(ns, "polyline");
  line.setAttribute("points", values.map((v, i) => `${(i * 100) / Math.max(1, values.length - 1)},${31 - ((v - low) / span) * 28}`).join(" "));
  Object.entries({ fill: "none", stroke: rising ? "#3ddc97" : "#ff6b81", "stroke-width": "1.6", "vector-effect": "non-scaling-stroke" }).forEach(([k, v]) => line.setAttribute(k, v));
  svg.append(line);
  return svg;
}
const money = (n) => n.toLocaleString("en-IN", { maximumFractionDigits: 2 });
function tile(d, removable) {
  const box = el("div", { className: "tile" }, el("span", { className: "name", textContent: d.name, title: `${d.symbol} · ${d.as_of || ""}` }));
  if (d.error) box.append(el("span", { className: "muted small", textContent: "No data right now" }));
  else {
    const up = d.change_percent >= 0;
    box.append(el("b", { textContent: money(d.price) }),
      el("span", { className: up ? "up" : "down", textContent: `${up ? "▲" : "▼"} ${Math.abs(d.change_percent).toFixed(2)}%` }),
      spark(d.history, d.history.at(-1) >= d.history[0]));
  }
  if (removable) box.append(el("button", { className: "remove", textContent: "×", ariaLabel: `Remove ${d.name}`, onclick: guard(async () => { await api("/api/markets/watchlist", { action: "remove", stock: d.symbol }); await loadMarkets(); }) }));
  return box;
}
function showDigest(last, next) {
  if (last) {
    $("#digest").textContent = [last.summary, last.analysis].filter(Boolean).join("\n\n");
    $("#digest").style.whiteSpace = "pre-wrap";
    $("#digest").classList.remove("muted");
  }
  $("#digest-time").textContent = [last && `Updated ${nice(last.time)}`, next && `Next: ${nice(next)}`].filter(Boolean).join(" · ");
}
async function loadMarkets(fresh) {
  if (!$("#indices").children.length) $("#indices").textContent = "Loading…";
  const data = await api("/api/markets" + (fresh ? "?refresh=1" : ""));
  $("#indices").replaceChildren(...data.overview.map((d) => tile(d)));
  $("#watchlist").replaceChildren(...data.watchlist.map((d) => tile(d, true)));
  showDigest(data.last, data.next);
}

async function loadStudio() {
  const data = await api("/api/studio");
  const box = $("#videos");
  const signature = JSON.stringify(data.videos);
  if (box.dataset.signature !== signature) {  // don't restart a video that is playing
    box.dataset.signature = signature;
    box.replaceChildren(...data.videos.map((v) => el("div", { className: "tile" },
      el("span", { className: "name", textContent: v.topic }),
      v.status === "ready" ? el("video", { src: `/videos/${v.file}`, controls: true, preload: "metadata" })
        : v.status === "failed" ? el("span", { className: "down small", textContent: "Failed" })
        : el("div", {}, el("span", { className: "muted small", textContent: `${v.status}…` }), el("progress", { max: 100, value: v.progress })),
      v.status === "ready" ? el("a", { href: `/videos/${v.file}`, download: v.file, textContent: "Download", className: "badge" }) : null,
      v.message ? el("span", { className: "muted small", textContent: v.message }) : null)));
    if (!data.videos.length) box.append(el("span", { className: "muted", textContent: "No videos yet." }));
  }
  const list = $("#scripts");
  list.replaceChildren(...data.scripts.map((s) => el("li", {},
    el("span", { className: "grow", textContent: `#${s.id} ${s.title}` }),
    el("button", { textContent: "View", onclick: guard(() => showScript(s.id)) }),
    el("button", { textContent: "Make video", onclick: guard(async () => { await api("/api/studio/video", { script_id: s.id, orientation: $("#video-form").elements.orientation.value }); await loadStudio(); }) }))));
  empty(list, "No scripts yet.");
}
async function showScript(id) {
  const { markdown } = await api(`/api/studio/script/${id}`);
  $("#script-view").textContent = markdown;
  $("#script-view").hidden = false;
}

async function loadAccess() {
  $("#folders").replaceChildren(...(status.folders || []).map((f) => el("li", {}, el("span", { className: "grow", textContent: f }))));
  empty($("#folders"), "No folders shared.");
  const { memories } = await api("/api/memories");
  $("#memories").replaceChildren(...memories.map((m) => el("li", {}, el("span", { className: "grow", textContent: m.text }), remover(`/api/memories/${m.id}`, loadAccess))));
  empty($("#memories"), "Nothing yet. Say “remember that I like short answers”.");
}

async function loadContacts() {
  const { contacts } = await api("/api/contacts");
  $("#contacts").replaceChildren(...contacts.map((c) => el("li", {},
    el("span", { className: "grow", textContent: c.name }),
    el("span", { className: "muted small", textContent: [c.phone && `+${c.phone}`, c.email].filter(Boolean).join(" · ") }),
    remover(`/api/contacts/${c.id}`, loadContacts))));
  empty($("#contacts"), "No contacts yet.");
  const { sent } = await api("/api/outbox");
  $("#outbox").replaceChildren(...sent.map((m) => el("li", {},
    el("span", { className: "grow", textContent: `${m.kind} to ${m.recipient}: ${m.preview}` }),
    el("span", { className: "muted small", textContent: nice(m.at) }))));
  empty($("#outbox"), "Nothing sent yet.");
}

async function loadStatus() {
  status = await api("/api/status");
  const chip = (id, text, ok) => { $(id).textContent = text; $(id).classList.toggle("ok", ok); };
  chip("#chip-brain", status.brain ? "Brain ready" : "Brain: add Gemini key", status.brain);
  chip("#chip-voice", status.voice ? "LiveKit voice" : "Browser voice", status.voice);
  if (document.body.dataset.mode !== status.mode) { document.body.dataset.mode = status.mode; buildQuick(); }
  chip("#chip-next", status.next_market_update ? `Next market update ${new Date(status.next_market_update).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}` : "Market updates off", Boolean(status.next_market_update));
}

let refreshing = false;
/* ---------- diet and calories ---------- */
const kcal = (n) => `${Math.round(n)} kcal`;
const macros = (t) => `protein ${Math.round(t.protein_g)} g · carbs ${Math.round(t.carbs_g)} g · fat ${Math.round(t.fat_g)} g`;
let dietState = null;
function renderEstimate(est, buttons) {
  if (!est.is_food) return el("div", { className: "food-card" }, "I couldn't see food there. Try describing it or a clearer photo.");
  const rows = est.items.map((i) => el("tr", {}, el("td", {}, `${i.name} (${i.portion})`), el("td", {}, kcal(i.calories))));
  return el("div", { className: "food-card" },
    el("h3", {}, est.dish || "Your meal"),
    el("div", { className: "big" }, kcal(est.total.calories)),
    el("div", { className: "muted small" }, macros(est.total)),
    el("table", {}, ...rows),
    el("div", { className: "muted small" }, `I'm ${est.confidence} confident. ${est.notes}`),
    el("div", { className: "row" }, ...buttons));
}
function renderPlan(plan) {
  const blocks = plan.meals.map((meal) => el("div", { className: "meal-block" },
    el("h4", {}, el("span", {}, `${meal.name} · ${meal.time}`), el("span", { className: "badge" }, kcal(meal.total.calories))),
    el("ul", {}, ...meal.items.map((i) => el("li", {}, `${i.food}, ${i.quantity} — ${kcal(i.calories)}`)))));
  return el("div", {},
    el("p", {}, plan.summary),
    ...blocks,
    el("p", { className: "badge" }, `Total ${kcal(plan.total.calories)} (target ${plan.target_calories}) · ${macros(plan.total)}`),
    ...plan.tips.map((t) => el("div", { className: "tip" }, `Tip: ${t}`)));
}
async function loadDiet() {
  const data = dietState = await api("/api/diet");
  const today = data.today;
  $("#diet-summary").textContent = today.target
    ? `${Math.round(today.total.calories)} of ${today.target} kcal · ${today.remaining >= 0 ? today.remaining + " left" : -today.remaining + " over"}`
    : `${Math.round(today.total.calories)} kcal so far`;
  const bar = $("#diet-bar");
  bar.hidden = !today.target;
  if (today.target) { bar.max = today.target; bar.value = Math.min(today.total.calories, today.target); bar.classList.toggle("over", today.remaining < 0); }
  $("#meals").replaceChildren(...(today.meals.length ? today.meals.map((m) => el("li", {},
    el("span", { className: "grow" }, m.name), el("span", { className: "badge" }, kcal(m.calories)),
    el("button", { ariaLabel: `Remove ${m.name}`, onclick: guard(async () => { await api(`/api/diet/meals/${m.id}`, {}, "DELETE"); await loadDiet(); }) }, "×")))
    : [el("li", { className: "muted" }, "Nothing logged today.")]));
  const form = $("#profile-form");
  if (data.profile && !form.dataset.filled) {
    form.dataset.filled = "1";
    for (const [k, v] of Object.entries(data.profile)) if (form.elements[k]) form.elements[k].value = v;
  }
  const t = data.targets;
  $("#targets").replaceChildren(...(t ? [["Daily target", kcal(t.calories)], ["Protein", `${t.protein_g} g`], ["Carbs", `${t.carbs_g} g`], ["Fat", `${t.fat_g} g`], ["BMI", t.bmi], ["Resting burn", kcal(t.bmr)]]
    .map(([k, v]) => el("div", {}, el("span", {}, k), String(v))) : []));
  $("#target-notes").textContent = t ? t.notes.join(" ") : "";
  $("#plan-view").replaceChildren(...(data.plan ? [renderPlan(data.plan)] : []));
  $("#diet-disclaimer").textContent = data.disclaimer;
}
function showEstimate(est) {
  const log = guard(async () => { await api("/api/diet/log", { last: true }); toast("Added to today's log."); $("#food-result").replaceChildren(); await loadDiet(); });
  const logAndPlan = guard(async () => {
    await api("/api/diet/log", { last: true });
    await loadDiet();
    $("#food-result").replaceChildren(el("div", { className: "food-card" }, "Planning the rest of your day…"));
    await planDay("Plan the rest of my day around what I just ate.");
    $("#food-result").replaceChildren();
    $("#plan-view").scrollIntoView({ behavior: "smooth" });
  });
  $("#food-result").replaceChildren(renderEstimate(est, [
    el("button", { className: "primary", onclick: log }, "Add to today's log"),
    el("button", { onclick: logAndPlan }, "Add and plan the rest of my day")]));
}
async function planDay(notes) {
  $("#plan-view").replaceChildren(el("p", { className: "muted" }, "Thinking about your day…"));
  try { await api("/api/diet/plan", { notes }); } finally { await loadDiet(); }
}
// Pictures are shrunk here first, so they upload quickly and privately.
function shrinkPicture(file) {
  // Read as a data: URL (the page's security policy allows those but not blob: pictures).
  return new Promise((resolve, reject) => {
    const reader = new FileReader(), image = new Image();
    reader.onerror = () => reject(new Error("I couldn't open that picture."));
    reader.onload = () => { image.src = reader.result; };
    image.onload = () => {
      const scale = Math.min(1, 1024 / Math.max(image.width, image.height));
      const canvas = el("canvas", { width: Math.max(1, Math.round(image.width * scale)), height: Math.max(1, Math.round(image.height * scale)) });
      canvas.getContext("2d").drawImage(image, 0, 0, canvas.width, canvas.height);
      resolve(canvas.toDataURL("image/jpeg", 0.85));
    };
    image.onerror = () => reject(new Error("I couldn't open that picture."));
    reader.readAsDataURL(file);
  });
}
function setupDiet() {
  onSubmit("#meal-form", async (form, data) => { await api("/api/diet/log", data); form.reset(); await loadDiet(); });
  onSubmit("#food-form", async (form, data) => {
    $("#food-result").replaceChildren(el("p", { className: "muted" }, "Counting…"));
    try { showEstimate(await api("/api/diet/estimate", data)); } catch (error) { $("#food-result").replaceChildren(); throw error; }
  });
  $("#food-photo").addEventListener("change", guard(async (event) => {
    const file = event.target.files[0];
    event.target.value = "";
    if (!file) return;
    $("#food-result").replaceChildren(el("p", { className: "muted" }, "Looking at your food…"));
    try { showEstimate(await api("/api/diet/photo", { image: await shrinkPicture(file) })); }
    catch (error) { $("#food-result").replaceChildren(); throw error; }
  }));
  onSubmit("#profile-form", async (form, data) => { await api("/api/diet/profile", data); form.dataset.filled = "1"; await loadDiet(); toast("Saved."); });
  onSubmit("#plan-form", async (form, data) => { await planDay(data.notes || ""); });
}

async function refreshAll() {
  if (refreshing) return;
  refreshing = true;
  const quiet = (p) => p.catch(() => {});
  await Promise.all([loadRoutines, loadReminders, loadStudio, loadAccess, loadStatus, loadDiet, loadContacts].map((f) => quiet(f())));
  refreshing = false;
}

/* ---------- wiring ---------- */
function onSubmit(selector, work) {
  $(selector).addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.target, button = event.submitter;
    if (button) button.disabled = true;
    await guard(work)(form, Object.fromEntries(new FormData(form)), button);
    if (button) button.disabled = false;
  });
}
async function sendTyped(text) {
  if (voice.mode === "live") return sendToAgent(text);
  const reply = await ask(text);
  if (voice.mode !== "off" || lastFailed || !reply) return;
  setState("speaking", "Speaking…");
  await speak(reply);
  if (voice.mode === "off") restState();
}
onSubmit("#chat", async () => {
  const text = $("#message").value.trim();
  if (!text) return;
  $("#message").value = "";
  await sendTyped(text);
});
onSubmit("#keys-form", async (form, data) => {
  const result = await api("/api/settings", data);
  form.reset();
  await refreshAll();
  toast(result.gemini ? "Saved. Clark's brain is ready." : "Saved.");
  if (data.LIVEKIT_URL || data.LIVEKIT_API_KEY || data.LIVEKIT_API_SECRET) toast("Restart Clark to switch on LiveKit voice.");
});
onSubmit("#contact-form", async (form, data) => { await api("/api/contacts", data); form.reset(); await loadContacts(); toast("Contact saved."); });
onSubmit("#login-form", async (form, data) => {
  try { await api("/api/login", data); location.reload(); }
  catch (error) { $("#login-error").textContent = error.message; }
});
onSubmit("#routine-form", async (form, data) => { await api("/api/routines", data); form.reset(); await loadRoutines(); });
onSubmit("#reminder-form", async (form, data) => { await api("/api/reminders", data); form.reset(); await loadReminders(); });
onSubmit("#watch-form", async (form, data) => { await api("/api/markets/watchlist", { action: "add", ...data }); form.reset(); await loadMarkets(true); });
onSubmit("#analyse-form", async (form, { q }) => {
  $("#analysis").textContent = "Analysing…";
  try {
    const d = await api(`/api/markets/analyse?opinion=1&q=${encodeURIComponent(q)}`);
    const percent = (v) => (v === null || v === undefined ? "–" : `${v > 0 ? "+" : ""}${v}%`);
    const facts = [["Price", `${money(d.price)} ${d.currency}`], ["Today", percent(d.change_percent)], ["1 week", percent(d.return_1_week_percent)], ["1 month", percent(d.return_1_month_percent)], ["3 months", percent(d.return_3_months_percent)], ["RSI (14)", d.rsi_14 ?? "–"], ["50-day average", d.average_50_day ?? "–"], ["200-day average", d.average_200_day ?? "–"], ["52-week range", `${d.low_52_week} – ${d.high_52_week}`]];
    $("#analysis").replaceChildren(el("h2", { textContent: `${d.name} (${d.symbol}) · ${d.as_of}`, style: "margin-top:14px" }),
      el("div", { className: "facts" }, ...facts.map(([k, v]) => el("div", {}, el("span", { textContent: k }), String(v)))),
      el("ul", {}, ...d.signals.map((s) => el("li", { textContent: s }))),
      d.opinion ? el("p", { textContent: d.opinion, style: "white-space:pre-wrap" }) : null);
  } catch (error) { $("#analysis").textContent = error.message; }
});
onSubmit("#video-form", async (form, data, button) => {
  if (button?.value === "script") {
    toast("Writing your script…");
    const script = await api("/api/studio/script", data);
    await loadStudio();
    await showScript(script.id);
  } else {
    await api("/api/studio/video", data);
    toast("Video queued. It will appear below.");
    await loadStudio();
  }
});
$("#update-now").addEventListener("click", guard(async (event) => {
  event.target.disabled = true;
  try { await api("/api/markets/update", {}); await loadMarkets(); await loadStatus(); }
  finally { event.target.disabled = false; }
}));
$("#refresh").addEventListener("click", guard(() => loadMarkets(true)));
$("#tabs").addEventListener("click", (event) => {
  const name = event.target.dataset.tab;
  if (!name) return;
  document.querySelectorAll("#tabs button").forEach((b) => b.classList.toggle("on", b.dataset.tab === name));
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("on", t.id === `tab-${name}`));
  if (name === "markets") guard(loadMarkets)();
});
const toggleTalk = guard(async () => {
  window.Notification?.permission === "default" && Notification.requestPermission();
  if (voice.mode === "off") await activate(); else await stopVoice();
});
$("#talk").addEventListener("click", toggleTalk);
$("#wake").addEventListener("click", () => {
  window.Notification?.permission === "default" && Notification.requestPermission();
  setWake(!wake.on);
  if (wake.on) speak("");  // lets the browser play my voice later
});
$("#chip-voice").addEventListener("click", () => {      // tap the Voice chip to test the voice
  speak("Yes boss, this is my voice. If you can hear me, talking works.");
});
$("#sound").addEventListener("click", () => voice.room?.startAudio().then(() => { $("#sound").hidden = true; }));
function buildQuick() {
  const mode = document.body.dataset.mode;
  $("#quick").replaceChildren();
  if (mode === "cloud") return;     // a hosted Clark can't open anything on your device
  const names = mode === "phone" ? ["YouTube", "Instagram", "WhatsApp", "Gmail", "Maps", "Camera", "Settings"]
    : ["YouTube", "Instagram", "WhatsApp", "Gmail", "Calculator", "File Explorer"];
  for (const name of names) {
    $("#quick").append(el("button", { textContent: name, onclick: guard(async () => { await api("/api/open", { name }); }) }));
  }
  if (mode === "desktop") $("#quick").append(el("button", { textContent: "Lock screen", onclick: guard(() => api("/api/lock", {})) }));
}

/* ---------- the phone: work for the Android app to carry out ---------- */
function startDeviceLoop() {
  if (!NATIVE || !NATIVE.run) return;
  window.clarkDeviceResult = (id, ok, data) => {
    api("/api/device/result", { id, ok, data }).catch(() => {});
  };
  (async function loop() {
    for (;;) {
      try {
        const { request } = await api("/api/device/next");
        if (request) NATIVE.run(JSON.stringify(request));
      } catch (error) {
        await new Promise((r) => setTimeout(r, 4000));   // offline or logged out: try again shortly
      }
    }
  })();
}

(async function start() {
  window.__clarkReady = true;      // the app checks this to know the real page (not Render's waking-up page) is showing
  if (NATIVE) document.body.dataset.app = "android";
  if ("serviceWorker" in navigator && (location.protocol === "https:" || location.hostname === "localhost")) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }
  const gate = await fetch("/api/auth").then((r) => r.json()).catch(() => ({ required: false }));
  if (gate.required && !gate.ok) { showLogin(); return; }
  setupDiet();
  await refreshAll();
  if (status.mode === "phone") startDeviceLoop();
  if (NATIVE?.changeServer) $("#change-server").addEventListener("click", () => NATIVE.changeServer());
  if (NATIVE?.setup) $("#phone-access").addEventListener("click", () => NATIVE.setup());
  bubble("clark", "Hello boss. Say “Hey Clark”, tap Talk, or type below.");
  restState();
  if (saved("clark-wake") === "1") setWake(true);
  setInterval(() => guard(pollNotifications)(), 5000);
  setInterval(refreshAll, 20000);
  setInterval(() => $("#tab-markets").classList.contains("on") && guard(loadMarkets)(), 120000);
  pollNotifications().catch(() => {});
})();
