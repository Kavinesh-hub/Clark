package app.clark.assistant;

import android.Manifest;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.content.pm.ServiceInfo;
import android.graphics.PixelFormat;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.provider.Settings;
import android.speech.RecognitionListener;
import android.speech.RecognizerIntent;
import android.speech.SpeechRecognizer;
import android.speech.tts.TextToSpeech;
import android.speech.tts.UtteranceProgressListener;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.view.WindowManager;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * The floating Clark ball. Drag it anywhere. Tap it, say what you want, and Clark does it
 * without opening the app: it listens, asks the Clark server, carries out phone actions and speaks back.
 */
public class BallService extends Service {

    private static BallService running;
    private static boolean visible = false;     // hidden while the Clark app is on screen

    private final Handler main = new Handler(Looper.getMainLooper());
    private WindowManager windows;
    private BallView ball;
    private MessageBox box;
    private String lastYou = "";
    private int ballSize = 0;
    private WindowManager.LayoutParams params;

    private TextToSpeech tts;
    private boolean ttsReady = false;
    private SpeechRecognizer recognizer;
    private volatile boolean busy = false;
    private boolean wakeOn = true;                 // always listening for "Hey Clark"
    private Runnable afterSpeech;
    private boolean appOnScreen = false;           // the Clark app uses the microphone itself while it is open
    private final Runnable wakeStart = () -> { if (!busy && wakeOn && !appOnScreen && ball != null) listen(true); };
    private static final Pattern WAKE = Pattern.compile(
            "(?i)\\b(?:hey|hi|hello|ok|okay)?\\s*(?:clark|clerk|clarke|klark|clar|lark)\\b[\\s,.!?:-]*");
    private final Runnable keepAlive = new Runnable() {
        @Override public void run() {
            ping();
            main.postDelayed(this, 8 * 60 * 1000L);       // a free server sleeps after ~15 quiet minutes
        }
    };
    private DeviceActions actions;
    private String server = "";

    /** Hides the floating ball while the Clark app itself is on screen. */
    public static void show(boolean shown) {
        visible = shown;
        BallService service = running;
        if (service != null && service.ball != null) {
            service.ball.setVisibility(shown ? View.VISIBLE : View.GONE);
            service.appOnScreen = !shown;
            if (!shown && service.box != null) service.box.dismiss();
            if (!shown) {
                service.main.removeCallbacks(service.wakeStart);
                if (!service.busy && service.recognizer != null) service.recognizer.cancel();
            } else {
                service.resumeWake(1000);
            }
        }
    }

    /** Starts the ball once the phone has allowed floating windows and the microphone. */
    public static void start(Context context) {
        if (!Settings.canDrawOverlays(context)) return;
        if (context.checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) return;
        Intent intent = new Intent(context, BallService.class);
        if (Build.VERSION.SDK_INT >= 26) context.startForegroundService(intent); else context.startService(intent);
    }

    @Override public IBinder onBind(Intent intent) { return null; }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent != null && "app.clark.assistant.TOGGLE_WAKE".equals(intent.getAction())) {
            wakeOn = !wakeOn;
            getSharedPreferences("clark", MODE_PRIVATE).edit().putBoolean("wake", wakeOn).apply();
            if (wakeOn) resumeWake(300); else if (!busy && recognizer != null) recognizer.cancel();
            say(wakeOn ? "Hey Clark is on" : "Hey Clark is off. Tap the ball to talk.");
        } else if (running == null) {
            wakeOn = getSharedPreferences("clark", MODE_PRIVATE).getBoolean("wake", true);
        }
        NotificationManager manager = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
        manager.createNotificationChannel(new NotificationChannel("clark-ball", "Clark ball",
                NotificationManager.IMPORTANCE_MIN));
        PendingIntent open = PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class),
                PendingIntent.FLAG_IMMUTABLE);
        Notification note = new Notification.Builder(this, "clark-ball")
                .setSmallIcon(android.R.drawable.ic_dialog_info)
                .setContentTitle("Clark is ready")
                .setContentText(wakeOn ? "Say \"Hey Clark\" or tap the ball" : "Tap the ball and speak")
                .setContentIntent(open)
                .addAction(new Notification.Action.Builder(null, wakeOn ? "Turn off Hey Clark" : "Turn on Hey Clark",
                        PendingIntent.getService(this, 1, new Intent(this, BallService.class)
                                .setAction("app.clark.assistant.TOGGLE_WAKE"), PendingIntent.FLAG_IMMUTABLE)).build())
                .build();
        if (Build.VERSION.SDK_INT >= 30) {
            startForeground(7, note, ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE);
        } else {
            startForeground(7, note);
        }
        SharedPreferences prefs = getSharedPreferences("clark", MODE_PRIVATE);
        server = prefs.getString("server", "");
        if (server.isEmpty()) server = BuildConfig.SERVER_URL;
        if (tts == null) {
            tts = new TextToSpeech(this, status -> {
                if (status == TextToSpeech.SUCCESS) {
                    ttsReady = true;
                    tts.setLanguage(new Locale("en", "IN"));
                    tts.setOnUtteranceProgressListener(new UtteranceProgressListener() {
                        @Override public void onStart(String id) { }
                        @Override public void onDone(String id) { main.post(BallService.this::speechEnded); }
                        @Override public void onError(String id) { main.post(BallService.this::speechEnded); }
                    });
                }
            });
        }
        if (actions == null) {
            actions = new DeviceActions(this, server, (id, ok, data) -> new Thread(() -> deliver(id, ok, data)).start(), null);
        }
        if (ball == null && Settings.canDrawOverlays(this)) addBall();
        if (running == null) {
            main.removeCallbacks(keepAlive);
            main.post(keepAlive);
            resumeWake(1500);
        }
        running = this;
        return START_STICKY;
    }

    // ---------------------------------------------------------------- the floating ball

    private void addBall() {
        windows = (WindowManager) getSystemService(WINDOW_SERVICE);
        final int size = Math.round(getResources().getDisplayMetrics().density * 84);
        ball = new BallView(this);
        box = new MessageBox(this, windows, main);
        ballSize = size;
        params = new WindowManager.LayoutParams(size, size, WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE | WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS,
                PixelFormat.TRANSLUCENT);
        params.gravity = Gravity.TOP | Gravity.START;
        final SharedPreferences prefs = getSharedPreferences("clark", MODE_PRIVATE);
        params.x = prefs.getInt("ball_x", 24);
        params.y = prefs.getInt("ball_y", 400);

        ball.setOnTouchListener(new View.OnTouchListener() {
            private float downX, downY;
            private int startX, startY;
            private boolean moved;
            private long downAt;

            @Override
            public boolean onTouch(View v, MotionEvent e) {
                switch (e.getActionMasked()) {
                    case MotionEvent.ACTION_DOWN:
                        downX = e.getRawX(); downY = e.getRawY();
                        startX = params.x; startY = params.y; moved = false;
                        downAt = System.currentTimeMillis();
                        return true;
                    case MotionEvent.ACTION_MOVE:
                        float dx = e.getRawX() - downX, dy = e.getRawY() - downY;
                        if (Math.abs(dx) > 12 || Math.abs(dy) > 12) moved = true;
                        if (moved) {
                            if (box != null) box.dismiss();
                            params.x = Math.max(0, startX + Math.round(dx));
                            params.y = Math.max(0, startY + Math.round(dy));
                            windows.updateViewLayout(ball, params);
                        }
                        return true;
                    case MotionEvent.ACTION_UP:
                        if (moved) {
                            prefs.edit().putInt("ball_x", params.x).putInt("ball_y", params.y).apply();
                        } else if (System.currentTimeMillis() - downAt > 700) {
                            Intent open = new Intent(BallService.this, MainActivity.class)
                                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_REORDER_TO_FRONT);
                            startActivity(open);           // press and hold opens the full app
                        } else {
                            tapped();                      // a quick tap: listen and do the work
                        }
                        return true;
                    default:
                        return false;
                }
            }
        });
        ball.setVisibility(visible ? View.VISIBLE : View.GONE);
        windows.addView(ball, params);
    }

    /** Shows what was said or answered in the card beside the ball. */
    private void say(String text) {
        if (text == null) return;
        String reply = text;
        if (text.startsWith("You: ")) {
            lastYou = text.substring(5);
            reply = "Thinking...";
        } else if (text.startsWith("Listening")) {
            lastYou = "";
        }
        if (box != null && params != null && ball != null && ball.getVisibility() == View.VISIBLE) {
            box.show(lastYou, reply, params.x, params.y, ballSize);
        } else {
            Toast.makeText(this, text, Toast.LENGTH_LONG).show();
        }
    }

    private void speak(String text, Runnable then) {
        if (ttsReady && text != null && !text.isEmpty()) {
            afterSpeech = then;
            tts.speak(text.replaceAll("[*#_`>]", ""), TextToSpeech.QUEUE_FLUSH, null, "clark");
        } else if (then != null) {
            then.run();
        }
    }

    private void speechEnded() {
        Runnable next = afterSpeech;
        afterSpeech = null;
        if (next != null) next.run();
    }

    /** Starts listening for "Hey Clark" again after a short pause. */
    private void resumeWake(long delayMs) {
        main.removeCallbacks(wakeStart);
        if (wakeOn && !busy) main.postDelayed(wakeStart, delayMs);
    }

    private void ping() {
        new Thread(() -> {
            try { http("GET", "/api/status", null, 25000); } catch (Exception ignored) { }
        }).start();
    }

    // ---------------------------------------------------------------- listening

    private void tapped() {
        if (busy) {
            busy = false;
            main.removeCallbacks(wakeStart);
            ball.setActive(false);
            if (recognizer != null) recognizer.cancel();
            if (tts != null) tts.stop();
            afterSpeech = null;
            resumeWake(800);
            return;
        }
        if (server.isEmpty()) { say("Open Clark once and set its address."); return; }
        ping();                                        // wakes a sleeping server while you speak
        if (tts != null) tts.stop();
        main.removeCallbacks(wakeStart);
        busy = true;
        ball.setActive(true);
        listen(false);
    }

    /** wake = quietly wait for "Hey Clark"; otherwise listen for one command. */
    private void listen(final boolean wake) {
        if (!SpeechRecognizer.isRecognitionAvailable(this)) {
            if (!wake) finish("This phone has no speech recognition.");
            return;
        }
        if (recognizer != null) recognizer.destroy();
        recognizer = SpeechRecognizer.createSpeechRecognizer(this);
        recognizer.setRecognitionListener(new RecognitionListener() {
            @Override public void onReadyForSpeech(Bundle p) { if (!wake) say("Listening..."); }
            @Override public void onBeginningOfSpeech() { }
            @Override public void onRmsChanged(float v) { }
            @Override public void onBufferReceived(byte[] b) { }
            @Override public void onEndOfSpeech() { }
            @Override public void onEvent(int t, Bundle b) { }
            @Override public void onPartialResults(Bundle b) { }

            @Override
            public void onResults(Bundle results) {
                ArrayList<String> list = results.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION);
                String heard = list == null || list.isEmpty() ? "" : list.get(0).trim();
                if (wake) { heardWake(heard); return; }
                if (heard.isEmpty()) { finish("I didn't hear anything. Tap and try again."); return; }
                runCommand(heard);
            }

            @Override
            public void onError(int code) {
                if (wake) {
                    // nobody said anything, or the microphone is busy: wait a little and listen again
                    boolean blocked = code == SpeechRecognizer.ERROR_RECOGNIZER_BUSY
                            || code == SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS
                            || code == SpeechRecognizer.ERROR_NETWORK || code == SpeechRecognizer.ERROR_SERVER;
                    if (!busy) resumeWake(blocked ? 5000 : 400);
                    return;
                }
                if (!busy) return;
                boolean quiet = code == SpeechRecognizer.ERROR_NO_MATCH || code == SpeechRecognizer.ERROR_SPEECH_TIMEOUT;
                finish(quiet ? "I didn't hear anything. Tap and try again." : "I couldn't listen (error " + code + ").");
            }
        });
        Intent intent = new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH);
        intent.putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM);
        intent.putExtra(RecognizerIntent.EXTRA_LANGUAGE, "en-IN");
        intent.putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, false);
        recognizer.startListening(intent);
    }

    /** What was heard while waiting: act only when it starts with, or contains, "Hey Clark". */
    private void heardWake(String heard) {
        Matcher m = WAKE.matcher(heard);
        if (heard.isEmpty() || !m.find()) { resumeWake(300); return; }
        String command = (heard.substring(0, m.start()) + " " + heard.substring(m.end())).trim();
        busy = true;
        if (ball != null) ball.setActive(true);
        if (command.length() > 2) {
            runCommand(command);                       // "Hey Clark, open WhatsApp" in one go
        } else {
            ping();
            speak("Yes boss, how can I help you?", () -> listen(false));
        }
    }

    private void runCommand(final String heard) {
        say("You: " + heard);
        new Thread(() -> converse(heard)).start();
    }

    private void finish(final String message) {
        main.post(() -> {
            busy = false;
            if (ball != null) ball.setActive(false);
            if (message != null && !message.isEmpty()) say(message);
            resumeWake(1200);
        });
    }

    // ---------------------------------------------------------------- talking to the Clark server

    private String http(String method, String path, String body, int timeoutMs) throws Exception {
        HttpURLConnection c = (HttpURLConnection) new URL(server + path).openConnection();
        c.setRequestMethod(method);
        c.setConnectTimeout(20000);
        c.setReadTimeout(timeoutMs);
        String cookie = android.webkit.CookieManager.getInstance().getCookie(server);
        if (cookie != null) c.setRequestProperty("Cookie", cookie);
        if (body != null) {
            c.setDoOutput(true);
            c.setRequestProperty("Content-Type", "application/json");
            c.setRequestProperty("X-Clark", "1");
            try (OutputStream out = c.getOutputStream()) { out.write(body.getBytes(StandardCharsets.UTF_8)); }
        }
        int code = c.getResponseCode();
        InputStream in = code >= 400 ? c.getErrorStream() : c.getInputStream();
        ByteArrayOutputStream buffer = new ByteArrayOutputStream();
        if (in != null) {
            byte[] chunk = new byte[8192];
            int n;
            while ((n = in.read(chunk)) > 0) buffer.write(chunk, 0, n);
        }
        String text = buffer.toString("UTF-8");
        if (code == 401 || code == 403) throw new IllegalStateException("Open the Clark app once and enter the access code.");
        if (code >= 400) {
            String message = "Clark had a problem (" + code + ").";
            try { message = new JSONObject(text).optString("error", message); } catch (Exception ignored) { }
            throw new IllegalStateException(message);
        }
        return text;
    }

    private void deliver(String id, boolean ok, Object data) {
        try {
            JSONObject body = new JSONObject();
            body.put("id", id);
            body.put("ok", ok);
            body.put("data", data == null ? JSONObject.NULL : data);
            http("POST", "/api/device/result", body.toString(), 30000);
        } catch (Exception ignored) { }
    }

    private void converse(String heard) {
        final boolean[] done = {false};
        // While Clark thinks, keep asking the server what to do on the phone, and do it.
        Thread worker = new Thread(() -> {
            while (!done[0]) {
                try {
                    JSONObject next = new JSONObject(http("GET", "/api/device/next", null, 35000));
                    final JSONObject request = next.optJSONObject("request");
                    if (request != null) {
                        main.post(() -> {
                            String id = request.optString("id");
                            try {
                                JSONObject args = request.optJSONObject("args");
                                actions.perform(id, request.optString("action"), args == null ? new JSONObject() : args);
                            } catch (Exception e) {
                                deliver(id, false, "The phone couldn't do that: " + e.getMessage());
                            }
                        });
                    }
                } catch (Exception e) {
                    try { Thread.sleep(1500); } catch (InterruptedException ignored) { return; }
                }
            }
        });
        worker.start();
        final Runnable slow = () -> say("Still working on it...");
        main.postDelayed(slow, 25000);
        String reply;
        try {
            Thread.sleep(400);       // let the first request reach the server so the phone counts as connected
            JSONObject body = new JSONObject().put("message", heard);
            JSONObject result = new JSONObject(http("POST", "/api/chat", body.toString(), 170000));
            reply = result.optString("reply", "");
            if (reply.isEmpty()) reply = "Done.";
        } catch (java.net.SocketTimeoutException e) {
            reply = "Clark's server is slow right now, it may be waking up. Please ask me again in a minute.";
        } catch (java.net.UnknownHostException e) {
            reply = "There is no internet connection.";
        } catch (Exception e) {
            reply = e.getMessage() == null ? "Clark couldn't be reached." : e.getMessage();
        }
        done[0] = true;
        main.removeCallbacks(slow);
        final String shown = reply;
        main.post(() -> {
            if (ball != null) ball.setActive(false);
            say(shown.length() > 300 ? shown.substring(0, 300) + "..." : shown);
            speak(shown.length() > 600 ? shown.substring(0, 600) : shown, () -> { busy = false; resumeWake(500); });
        });
    }

    @Override
    public void onDestroy() {
        if (ball != null && windows != null) {
            try { windows.removeView(ball); } catch (RuntimeException ignored) { }
        }
        main.removeCallbacks(wakeStart);
        main.removeCallbacks(keepAlive);
        if (box != null) box.dismiss();
        if (recognizer != null) recognizer.destroy();
        if (tts != null) tts.shutdown();
        ball = null;
        running = null;
        super.onDestroy();
    }
}
