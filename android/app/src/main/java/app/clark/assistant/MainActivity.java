package app.clark.assistant;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.hardware.camera2.CameraManager;
import android.location.Location;
import android.location.LocationManager;
import android.media.AudioManager;
import android.net.Uri;
import android.os.BatteryManager;
import android.os.Build;
import android.os.Bundle;
import android.provider.AlarmClock;
import android.provider.ContactsContract;
import android.provider.MediaStore;
import android.provider.Settings;
import android.speech.RecognitionListener;
import android.speech.RecognizerIntent;
import android.speech.SpeechRecognizer;
import android.speech.tts.TextToSpeech;
import android.speech.tts.UtteranceProgressListener;
import android.telephony.SmsManager;
import android.util.Base64;
import android.view.View;
import android.webkit.JavascriptInterface;
import android.webkit.PermissionRequest;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.EditText;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.URLEncoder;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.Locale;
import java.util.Map;

/** Shows the hosted Clark and carries out the phone actions Clark asks for. */
public class MainActivity extends Activity {

    private static final String PREFS = "clark";
    private static final String KEY_SERVER = "server";
    private static final int REQ_PERMISSION = 100;
    private static final int REQ_PHOTO = 200;
    private static final int REQ_FILE = 201;

    private WebView web;
    private String server = "";
    private String error = "";

    private TextToSpeech tts;
    private boolean ttsReady = false;
    private SpeechRecognizer recognizer;

    private ValueCallback<Uri[]> fileCallback;
    private PermissionRequest webPermission;

    private String photoId;
    private Uri photoUri;

    /** Actions waiting for the user to answer a permission dialog. */
    private final Map<Integer, Runnable> waitingForPermission = new HashMap<>();
    private final Map<Integer, Runnable> deniedPermission = new HashMap<>();
    private int nextPermissionCode = REQ_PERMISSION;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        web = new WebView(this);
        setContentView(web);

        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setUserAgentString(s.getUserAgentString() + " ClarkAndroid/1.0");
        android.webkit.CookieManager.getInstance().setAcceptCookie(true);
        android.webkit.CookieManager.getInstance().setAcceptThirdPartyCookies(web, false);

        web.setDownloadListener((url, agent, disposition, mime, length) -> {
            try {
                android.app.DownloadManager.Request download = new android.app.DownloadManager.Request(Uri.parse(url));
                download.addRequestHeader("Cookie", android.webkit.CookieManager.getInstance().getCookie(url));
                download.setMimeType(mime);
                download.setNotificationVisibility(
                        android.app.DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
                download.setDestinationInExternalPublicDir(android.os.Environment.DIRECTORY_DOWNLOADS,
                        android.webkit.URLUtil.guessFileName(url, disposition, mime));
                ((android.app.DownloadManager) getSystemService(DOWNLOAD_SERVICE)).enqueue(download);
                Toast.makeText(this, "Saving to Downloads", Toast.LENGTH_SHORT).show();
            } catch (Exception e) {
                Toast.makeText(this, "Couldn't save the file", Toast.LENGTH_SHORT).show();
            }
        });
        web.addJavascriptInterface(new Bridge(), "ClarkAndroid");
        web.setWebViewClient(new Client());
        web.setWebChromeClient(new Chrome());

        tts = new TextToSpeech(this, status -> {
            if (status == TextToSpeech.SUCCESS) {
                ttsReady = true;
                tts.setLanguage(new Locale("en", "IN"));
                tts.setOnUtteranceProgressListener(new UtteranceProgressListener() {
                    @Override public void onStart(String id) { }
                    @Override public void onDone(String id) { js("window.onNativeSpoken && window.onNativeSpoken()"); }
                    @Override public void onError(String id) { js("window.onNativeSpoken && window.onNativeSpoken()"); }
                });
            }
        });

        ArrayList<String> wanted = new ArrayList<>();
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            wanted.add(Manifest.permission.RECORD_AUDIO);
        }
        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            wanted.add(Manifest.permission.POST_NOTIFICATIONS);
        }
        if (!wanted.isEmpty()) requestPermissions(wanted.toArray(new String[0]), nextPermissionCode++);

        SharedPreferences prefs = getSharedPreferences(PREFS, MODE_PRIVATE);
        server = prefs.getString(KEY_SERVER, "");
        if (server.isEmpty()) server = BuildConfig.SERVER_URL;
        if (server.isEmpty()) askForServer(false); else load();
        setUpFloatingBall();
    }

    // ---------------------------------------------------------------- the floating ball

    private void setUpFloatingBall() {
        if (Settings.canDrawOverlays(this)) { BallService.start(this); return; }
        final SharedPreferences prefs = getSharedPreferences(PREFS, MODE_PRIVATE);
        if (prefs.getBoolean("ball_asked", false)) return;
        prefs.edit().putBoolean("ball_asked", true).apply();
        skipExtras = true;              // one question at a time: the files and screen question comes next time
        new AlertDialog.Builder(this)
                .setTitle("Floating Clark ball")
                .setMessage("Clark can float over your other apps as a ball you can drag. Tap it to talk. "
                        + "Allow \"Display over other apps\" for Clark on the next screen.")
                .setPositiveButton("Allow", (d, w) -> startActivity(new Intent(
                        Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:" + getPackageName()))))
                .setNegativeButton("Not now", null)
                .show();
    }

    private boolean skipExtras = false;

    /** Offers the two phone switches that let Clark open files and see or tap the screen. */
    private void offerExtras(boolean force) {
        final SharedPreferences prefs = getSharedPreferences(PREFS, MODE_PRIVATE);
        final boolean files = Build.VERSION.SDK_INT < 30 || android.os.Environment.isExternalStorageManager();
        final boolean screen = ClarkAccess.get() != null;
        if (files && screen) {
            if (force) Toast.makeText(this, "Files and screen access are both on.", Toast.LENGTH_SHORT).show();
            return;
        }
        if (!force && prefs.getBoolean("extras_asked", false)) return;
        prefs.edit().putBoolean("extras_asked", true).apply();
        AlertDialog.Builder dialog = new AlertDialog.Builder(this)
                .setTitle("Let Clark use the whole phone")
                .setMessage("To open your files and folders, and to see the screen and tap or type in other apps, "
                        + "Clark needs two switches in the phone's Settings:\n\n"
                        + "1. All files access: " + (files ? "ON" : "off") + "\n"
                        + "2. Accessibility (screen): " + (screen ? "ON" : "off") + "\n\n"
                        + "If Android says \"restricted setting\": Settings, Apps, Clark, the three dots at the top right, "
                        + "Allow restricted settings. Then turn the switch on.")
                .setNegativeButton("Later", null);
        if (!files) {
            dialog.setPositiveButton("Allow files", (d, w) -> {
                try {
                    startActivity(new Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION,
                            Uri.parse("package:" + getPackageName())));
                } catch (Exception e) {
                    startActivity(new Intent(Settings.ACTION_MANAGE_ALL_FILES_ACCESS_PERMISSION));
                }
            });
        }
        if (!screen) {
            dialog.setNeutralButton("Allow screen", (d, w) ->
                    startActivity(new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)));
        }
        dialog.show();
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (Settings.canDrawOverlays(this)) BallService.start(this);
        BallService.show(false);        // inside the app the page's own fixed ball is shown
        if (skipExtras) skipExtras = false; else offerExtras(false);
    }

    @Override
    protected void onPause() {
        BallService.show(true);
        super.onPause();
    }

    // ---------------------------------------------------------------- page loading

    private int checks;

    private void load() {
        error = "";
        checks = 0;
        web.loadUrl(server);
        web.postDelayed(this::checkLoaded, 12000);
    }

    /** A sleeping free server shows a waiting page; keep reloading until the real Clark page appears. */
    private void checkLoaded() {
        if (isFinishing() || !error.isEmpty() || ++checks > 15) return;
        web.evaluateJavascript("window.__clarkReady === true", value -> {
            if (!"true".equals(value)) web.reload();
            web.postDelayed(this::checkLoaded, 12000);
        });
    }

    private void askForServer(boolean cancelable) {
        final EditText box = new EditText(this);
        box.setHint("https://your-clark.example.com");
        box.setSingleLine(true);
        box.setText(server);
        new AlertDialog.Builder(this)
                .setTitle("Clark address")
                .setMessage("Type the address of your Clark, for example https://clark.onrender.com")
                .setView(box)
                .setCancelable(cancelable)
                .setPositiveButton("Connect", (d, w) -> {
                    String value = box.getText().toString().trim();
                    if (!value.matches("(?i)^https?://.+")) value = "https://" + value;
                    if (value.equals("https://")) { askForServer(cancelable); return; }
                    server = value;
                    getSharedPreferences(PREFS, MODE_PRIVATE).edit().putString(KEY_SERVER, server).apply();
                    load();
                })
                .show();
    }

    private String host(String url) {
        try { return Uri.parse(url).getHost(); } catch (Exception e) { return null; }
    }

    private class Client extends WebViewClient {
        @Override
        public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
            Uri uri = request.getUrl();
            String mine = host(server);
            if (mine != null && mine.equalsIgnoreCase(uri.getHost())) return false;
            try {
                startActivity(new Intent(Intent.ACTION_VIEW, uri));
            } catch (ActivityNotFoundException ignored) { }
            return true;
        }

        @Override
        public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError err) {
            if (!request.isForMainFrame()) return;
            error = String.valueOf(err.getDescription());
            checks = 99;
            String page = "<html><head><meta name='viewport' content='width=device-width,initial-scale=1'></head>"
                    + "<body style='font-family:sans-serif;background:#0b1830;color:#eaf2ff;text-align:center;padding:48px 24px'>"
                    + "<h2>Clark can't be reached</h2><p>Check the internet, then try again.</p>"
                    + "<p style='opacity:.6;font-size:13px'>" + error.replace("<", "&lt;") + "</p>"
                    + "<p><button style='font-size:18px;padding:12px 28px;border-radius:12px;border:0;background:#2f7bff;color:white' "
                    + "onclick='ClarkAndroid.retry()'>Try again</button></p>"
                    + "<p><button style='font-size:15px;padding:10px 20px;border-radius:12px;border:1px solid #2f7bff;background:none;color:#9cc2ff' "
                    + "onclick='ClarkAndroid.changeServer()'>Change address</button></p></body></html>";
            view.loadDataWithBaseURL(null, page, "text/html", "utf-8", null);
        }
    }

    private class Chrome extends WebChromeClient {
        @Override
        public void onPermissionRequest(final PermissionRequest request) {
            runOnUiThread(() -> {
                boolean wantsMic = false;
                for (String r : request.getResources()) {
                    if (PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(r)) wantsMic = true;
                }
                if (!wantsMic) { request.deny(); return; }
                if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
                    request.grant(new String[]{PermissionRequest.RESOURCE_AUDIO_CAPTURE});
                } else {
                    webPermission = request;
                    int code = nextPermissionCode++;
                    waitingForPermission.put(code, () -> {
                        if (webPermission != null) webPermission.grant(new String[]{PermissionRequest.RESOURCE_AUDIO_CAPTURE});
                        webPermission = null;
                    });
                    deniedPermission.put(code, () -> {
                        if (webPermission != null) webPermission.deny();
                        webPermission = null;
                    });
                    requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, code);
                }
            });
        }

        @Override
        public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback, FileChooserParams params) {
            if (fileCallback != null) fileCallback.onReceiveValue(null);
            fileCallback = callback;
            try {
                startActivityForResult(params.createIntent(), REQ_FILE);
            } catch (ActivityNotFoundException e) {
                fileCallback = null;
                return false;
            }
            return true;
        }
    }

    // ---------------------------------------------------------------- helpers

    private void js(final String code) {
        runOnUiThread(() -> web.evaluateJavascript(code, null));
    }

    private static String quote(String text) {
        return JSONObject.quote(text == null ? "" : text);
    }

    private void reply(String id, boolean ok, Object data) {
        String payload;
        if (data == null) payload = "null";
        else if (data instanceof JSONObject || data instanceof JSONArray) payload = data.toString();
        else payload = quote(String.valueOf(data));
        js("window.clarkDeviceResult(" + quote(id) + "," + ok + "," + payload + ")");
    }

    private void fail(String id, String message) { reply(id, false, message); }

    private final DeviceActions.Host actionHost = new DeviceActions.Host() {
        @Override
        public void ask(String permission, Runnable granted, Runnable denied) {
            int code = nextPermissionCode++;
            waitingForPermission.put(code, granted);
            deniedPermission.put(code, denied);
            requestPermissions(new String[]{permission}, code);
        }

        @Override
        public void photo(String id) { MainActivity.this.photo(id); }
    };

    private DeviceActions actions;

    @Override
    public void onRequestPermissionsResult(int code, String[] permissions, int[] results) {
        BallService.start(this);        // starts only when floating windows and the microphone are both allowed
        Runnable ok = waitingForPermission.remove(code);
        Runnable no = deniedPermission.remove(code);
        boolean granted = results.length > 0 && results[0] == PackageManager.PERMISSION_GRANTED;
        if (granted && ok != null) ok.run();
        else if (!granted && no != null) no.run();
    }

    // ---------------------------------------------------------------- the bridge

    private class Bridge {

        @JavascriptInterface
        public void run(final String json) {
            runOnUiThread(() -> {
                String id = "";
                try {
                    JSONObject request = new JSONObject(json);
                    id = request.optString("id");
                    JSONObject args = request.optJSONObject("args");
                    if (args == null) args = new JSONObject();
                    if (actions == null) actions = new DeviceActions(MainActivity.this, server,
                            (rid, ok, data) -> reply(rid, ok, data), actionHost);
                    actions.perform(id, request.optString("action"), args);
                } catch (Exception e) {
                    fail(id, "The phone couldn't do that: " + e.getMessage());
                }
            });
        }

        @JavascriptInterface
        public void speak(final String text) {
            runOnUiThread(() -> {
                if (!ttsReady) { js("window.onNativeSpoken && window.onNativeSpoken()"); return; }
                tts.speak(text, TextToSpeech.QUEUE_FLUSH, null, "clark");
            });
        }

        @JavascriptInterface
        public void stopSpeaking() {
            runOnUiThread(() -> { if (tts != null) tts.stop(); });
        }

        @JavascriptInterface
        public void listen() {
            runOnUiThread(MainActivity.this::startListening);
        }

        @JavascriptInterface
        public void stopListening() {
            runOnUiThread(() -> { if (recognizer != null) recognizer.cancel(); });
        }

        @JavascriptInterface
        public void setup() {
            runOnUiThread(() -> offerExtras(true));
        }

        @JavascriptInterface
        public void changeServer() {
            runOnUiThread(() -> askForServer(true));
        }

        @JavascriptInterface
        public void retry() {
            runOnUiThread(MainActivity.this::load);
        }
    }

    // ---------------------------------------------------------------- listening

    private void startListening() {
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            int code = nextPermissionCode++;
            waitingForPermission.put(code, this::startListening);
            deniedPermission.put(code, () -> js("window.onNativeSpeechError && window.onNativeSpeechError("
                    + quote("Allow the microphone for Clark to talk to me.") + ")"));
            requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, code);
            return;
        }
        if (!SpeechRecognizer.isRecognitionAvailable(this)) {
            js("window.onNativeSpeechError && window.onNativeSpeechError("
                    + quote("This phone has no speech recognition. Install or enable Google.") + ")");
            return;
        }
        if (recognizer != null) recognizer.destroy();
        recognizer = SpeechRecognizer.createSpeechRecognizer(this);
        recognizer.setRecognitionListener(new RecognitionListener() {
            @Override public void onReadyForSpeech(Bundle p) { }
            @Override public void onBeginningOfSpeech() { }
            @Override public void onRmsChanged(float v) { }
            @Override public void onBufferReceived(byte[] b) { }
            @Override public void onEndOfSpeech() { }
            @Override public void onEvent(int t, Bundle b) { }
            @Override public void onPartialResults(Bundle b) { }

            @Override
            public void onResults(Bundle results) {
                ArrayList<String> list = results.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION);
                String text = list == null || list.isEmpty() ? "" : list.get(0);
                js("window.onNativeSpeech && window.onNativeSpeech(" + quote(text) + ")");
            }

            @Override
            public void onError(int code) {
                boolean quiet = code == SpeechRecognizer.ERROR_NO_MATCH
                        || code == SpeechRecognizer.ERROR_SPEECH_TIMEOUT
                        || code == SpeechRecognizer.ERROR_CLIENT;
                js("window.onNativeSpeechError && window.onNativeSpeechError("
                        + quote(quiet ? "" : "I couldn't hear you (error " + code + ").") + ")");
            }
        });
        Intent intent = new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH);
        intent.putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM);
        intent.putExtra(RecognizerIntent.EXTRA_LANGUAGE, "en-IN");
        intent.putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, false);
        recognizer.startListening(intent);
    }

    // ---------------------------------------------------------------- the camera

    private void photo(String id) {
        if (photoId != null) { fail(id, "The camera is already open."); return; }
        try {
            ContentValues values = new ContentValues();
            values.put(MediaStore.Images.Media.DISPLAY_NAME, "clark-" + System.currentTimeMillis() + ".jpg");
            values.put(MediaStore.Images.Media.MIME_TYPE, "image/jpeg");
            photoUri = getContentResolver().insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, values);
            if (photoUri == null) { fail(id, "Couldn't prepare a place for the photo."); return; }
            photoId = id;
            Intent intent = new Intent(MediaStore.ACTION_IMAGE_CAPTURE).putExtra(MediaStore.EXTRA_OUTPUT, photoUri);
            startActivityForResult(intent, REQ_PHOTO);
        } catch (ActivityNotFoundException e) {
            photoId = null;
            fail(id, "This phone has no camera app.");
        } catch (Exception e) {
            photoId = null;
            fail(id, "Couldn't open the camera: " + e.getMessage());
        }
    }

    @Override
    protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (request == REQ_FILE) {
            if (fileCallback != null) {
                fileCallback.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(result, data));
                fileCallback = null;
            }
            return;
        }
        if (request != REQ_PHOTO || photoId == null) return;
        String id = photoId;
        Uri uri = photoUri;
        photoId = null;
        photoUri = null;
        if (result != RESULT_OK) {
            if (uri != null) getContentResolver().delete(uri, null, null);
            fail(id, "No photo was taken.");
            return;
        }
        try {
            BitmapFactory.Options bounds = new BitmapFactory.Options();
            bounds.inJustDecodeBounds = true;
            try (InputStream in = getContentResolver().openInputStream(uri)) {
                BitmapFactory.decodeStream(in, null, bounds);
            }
            int sample = 1;
            while (Math.max(bounds.outWidth, bounds.outHeight) / sample > 2560) sample *= 2;
            BitmapFactory.Options options = new BitmapFactory.Options();
            options.inSampleSize = sample;
            Bitmap bitmap;
            try (InputStream in = getContentResolver().openInputStream(uri)) {
                bitmap = BitmapFactory.decodeStream(in, null, options);
            }
            if (bitmap == null) throw new IllegalStateException("unreadable picture");
            int longest = Math.max(bitmap.getWidth(), bitmap.getHeight());
            if (longest > 1280) {
                float scale = 1280f / longest;
                bitmap = Bitmap.createScaledBitmap(bitmap, Math.round(bitmap.getWidth() * scale),
                        Math.round(bitmap.getHeight() * scale), true);
            }
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            bitmap.compress(Bitmap.CompressFormat.JPEG, 85, out);
            JSONObject json = new JSONObject();
            json.put("base64", Base64.encodeToString(out.toByteArray(), Base64.NO_WRAP));
            json.put("mime", "image/jpeg");
            reply(id, true, json);
        } catch (Exception e) {
            fail(id, "Couldn't read the photo: " + e.getMessage());
        } finally {
            if (uri != null) getContentResolver().delete(uri, null, null);   // don't leave it in the gallery
        }
    }

    // ---------------------------------------------------------------- lifecycle

    @Override
    public void onBackPressed() {
        if (web.canGoBack()) web.goBack(); else super.onBackPressed();
    }

    @Override
    protected void onDestroy() {
        if (tts != null) tts.shutdown();
        if (recognizer != null) recognizer.destroy();
        web.destroy();
        super.onDestroy();
    }
}
