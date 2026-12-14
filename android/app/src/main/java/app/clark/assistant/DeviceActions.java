package app.clark.assistant;

import android.Manifest;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.ContentValues;
import android.content.ContentUris;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.hardware.camera2.CameraManager;
import android.location.Location;
import android.location.LocationManager;
import android.media.AudioManager;
import android.net.Uri;
import android.os.BatteryManager;
import android.os.Build;
import android.provider.AlarmClock;
import android.provider.ContactsContract;
import android.provider.MediaStore;
import android.os.Environment;
import android.provider.Settings;
import android.util.Base64;
import android.webkit.MimeTypeMap;
import android.telephony.SmsManager;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.io.FileInputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.List;
import java.util.Locale;

/** Carries out the phone actions Clark asks for. Used by the app screen and by the floating ball. */
public class DeviceActions {

    public interface Sink { void reply(String id, boolean ok, Object data); }

    /** Things only a visible screen can do: asking for a permission, and taking a photo. */
    public interface Host {
        void ask(String permission, Runnable granted, Runnable denied);
        void photo(String id);
    }

    private final Context ctx;
    private final Sink sink;
    private final Host host;
    private final String server;

    public DeviceActions(Context ctx, String server, Sink sink, Host host) {
        this.ctx = ctx;
        this.server = server;
        this.sink = sink;
        this.host = host;
    }

    private void reply(String id, boolean ok, Object data) { sink.reply(id, ok, data); }

    private void fail(String id, String message) { reply(id, false, message); }

    /** Runs the action once the permission is granted; asks first if a screen is available. */
    private void withPermission(final String id, final String permission, final String why, final Runnable action) {
        if (ctx.checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED) { action.run(); return; }
        if (host == null) {
            fail(id, "Clark needs permission for " + why + ". Open the Clark app once and allow it.");
            return;
        }
        host.ask(permission, action, () -> fail(id, "The permission for " + why + " was not allowed. "
                + "Allow it in the phone's settings for Clark, then ask me again."));
    }

    private void startOrFail(String id, Intent intent, Object okData, String failMessage) {
        try {
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            ctx.startActivity(intent);
            reply(id, true, okData);
        } catch (ActivityNotFoundException | SecurityException e) {
            fail(id, failMessage);
        }
    }

    private static String digits(String number) {
        return number == null ? "" : number.replaceAll("[^0-9+]", "");
    }

    // ---------------------------------------------------------------- posting a video

    /** Downloads a finished video from Clark and opens it in the YouTube app, ready to upload. */
    private void shareVideo(final String id, final String path, final String title, final String text) {
        new Thread(() -> {
            try {
                HttpURLConnection c = (HttpURLConnection) new URL(server + path).openConnection();
                String cookie = android.webkit.CookieManager.getInstance().getCookie(server);
                if (cookie != null) c.setRequestProperty("Cookie", cookie);
                c.setConnectTimeout(20000);
                c.setReadTimeout(120000);
                if (c.getResponseCode() != 200) { fail(id, "The video couldn't be downloaded (code " + c.getResponseCode() + ")."); return; }
                ContentValues values = new ContentValues();
                values.put(MediaStore.Video.Media.DISPLAY_NAME, "clark-" + System.currentTimeMillis() + ".mp4");
                values.put(MediaStore.Video.Media.MIME_TYPE, "video/mp4");
                values.put(MediaStore.Video.Media.RELATIVE_PATH, "Movies/Clark");
                values.put(MediaStore.Video.Media.IS_PENDING, 1);
                Uri uri = ctx.getContentResolver().insert(MediaStore.Video.Media.EXTERNAL_CONTENT_URI, values);
                if (uri == null) { fail(id, "Couldn't save the video on the phone."); return; }
                try (InputStream in = c.getInputStream(); OutputStream out = ctx.getContentResolver().openOutputStream(uri)) {
                    byte[] buffer = new byte[65536];
                    int n;
                    while ((n = in.read(buffer)) > 0) out.write(buffer, 0, n);
                }
                values.clear();
                values.put(MediaStore.Video.Media.IS_PENDING, 0);
                ctx.getContentResolver().update(uri, values, null, null);
                Intent send = new Intent(Intent.ACTION_SEND).setType("video/mp4")
                        .putExtra(Intent.EXTRA_STREAM, uri)
                        .putExtra(Intent.EXTRA_SUBJECT, title)
                        .putExtra(Intent.EXTRA_TEXT, text)
                        .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK);
                try {
                    ctx.startActivity(new Intent(send).setPackage("com.google.android.youtube"));
                    reply(id, true, "opened in YouTube");
                } catch (ActivityNotFoundException e) {
                    ctx.startActivity(Intent.createChooser(send, "Post video").addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
                    reply(id, true, "opened the share list (YouTube app not found)");
                }
            } catch (Exception e) {
                fail(id, "Couldn't open the video for posting: " + e.getMessage());
            }
        }).start();
    }

    // ---------------------------------------------------------------- phone actions

    public void perform(final String id, String action, final JSONObject args) throws Exception {
        switch (action) {
            case "open_app": openApp(id, args.optString("package"), args.optString("name")); break;
            case "list_apps": listApps(id); break;
            case "list_folder": listFolder(id, args.optString("path")); break;
            case "find_files": findFiles(id, args.optString("name"), args.optString("folder")); break;
            case "read_file": readFile(id, args.optString("path")); break;
            case "open_file": openFile(id, args.optString("path")); break;
            case "screen_text": screenText(id); break;
            case "screenshot": screenshot(id); break;
            case "tap": needAccess(id, a -> {
                    boolean ok = a.tap(args.optString("text"));
                    reply(id, ok, ok ? "tapped" : "I couldn't find that on the screen."); }); break;
            case "type_text": needAccess(id, a -> {
                    boolean ok = a.type(args.optString("text"), args.optBoolean("append"));
                    reply(id, ok, ok ? "typed" : "There is no text box to type in on this screen."); }); break;
            case "press": needAccess(id, a -> {
                    boolean ok = a.press(args.optString("key"));
                    reply(id, ok, ok ? "done" : "That button isn't available."); }); break;
            case "scroll": needAccess(id, a -> {
                    boolean ok = a.scroll("down".equals(args.optString("direction", "down")));
                    reply(id, ok, ok ? "scrolled" : "Nothing on this screen scrolls."); }); break;
            case "open_settings": openSettings(id, args.optString("page")); break;
            case "open_url": {
                String url = args.optString("url");
                startOrFail(id, new Intent(Intent.ACTION_VIEW, Uri.parse(url)), "opened",
                        "No app on the phone can open that address.");
                break;
            }
            case "whatsapp": whatsapp(id, args.optString("phone"), args.optString("text")); break;
            case "sms": sms(id, args.optString("phone"), args.optString("text")); break;
            case "call": call(id, args.optString("phone")); break;
            case "contacts": contacts(id); break;
            case "battery": battery(id); break;
            case "location": location(id); break;
            case "torch": torch(id, args.optBoolean("on")); break;
            case "volume": volume(id, args.optInt("level", 7)); break;
            case "notify": notifyUser(id, args.optString("title"), args.optString("text")); break;
            case "clipboard_get": clipboardGet(id); break;
            case "clipboard_set": clipboardSet(id, args.optString("text")); break;
            case "alarm": alarm(id, args.optInt("hour"), args.optInt("minute"), args.optString("label")); break;
            case "navigate": navigate(id, args.optString("place")); break;
            case "photo": if (host != null) host.photo(id); else fail(id, "Taking photos works from inside the Clark app."); break;
            case "share_video": shareVideo(id, args.optString("url"), args.optString("title"), args.optString("text")); break;
            default: fail(id, "This version of the app doesn't know how to " + action + ".");
        }
    }

    /** Opens an app by package name, or by the name shown under its icon (any installed app works). */
    private void openApp(String id, String pkg, String name) {
        if (pkg != null && !pkg.isEmpty()) {
            Intent launch = ctx.getPackageManager().getLaunchIntentForPackage(pkg);
            if (launch != null) { startOrFail(id, launch, "opened", "Couldn't open " + pkg); return; }
        }
        String wanted = name == null ? "" : name.trim().toLowerCase(Locale.ROOT);
        if (!wanted.isEmpty()) {
            String best = null;
            int bestRank = 9;
            for (String[] app : installedApps()) {
                String label = app[0].toLowerCase(Locale.ROOT);
                int rank = label.equals(wanted) ? 0 : label.startsWith(wanted) ? 1 : label.contains(wanted) ? 2
                        : wanted.contains(label) && label.length() > 2 ? 3 : 9;
                if (rank < bestRank) { bestRank = rank; best = app[1]; }
            }
            if (best != null) {
                Intent launch = ctx.getPackageManager().getLaunchIntentForPackage(best);
                if (launch != null) { startOrFail(id, launch, "opened", "Couldn't open " + name); return; }
            }
        }
        if (pkg != null && !pkg.isEmpty()) {
            Intent store = new Intent(Intent.ACTION_VIEW, Uri.parse("market://details?id=" + pkg));
            try {
                store.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                ctx.startActivity(store);
                reply(id, true, "not installed, opened the Play Store");
                return;
            } catch (ActivityNotFoundException ignored) { }
        }
        fail(id, "I couldn't find an app called " + (name == null || name.isEmpty() ? pkg : name)
                + " on this phone. Ask me to list your apps.");
    }

    /** Every app with a launcher icon: {label, package}. */
    private List<String[]> installedApps() {
        Intent main = new Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER);
        List<String[]> apps = new ArrayList<>();
        for (android.content.pm.ResolveInfo info : ctx.getPackageManager().queryIntentActivities(main, 0)) {
            apps.add(new String[]{String.valueOf(info.loadLabel(ctx.getPackageManager())), info.activityInfo.packageName});
        }
        Collections.sort(apps, (x, y) -> x[0].compareToIgnoreCase(y[0]));
        return apps;
    }

    private void listApps(String id) {
        JSONArray names = new JSONArray();
        for (String[] app : installedApps()) names.put(app[0]);
        reply(id, true, names);
    }

    // ---------------------------------------------------------------- files and folders

    private boolean fileAccess(String id) {
        if (Build.VERSION.SDK_INT >= 30 && !Environment.isExternalStorageManager()) {
            try {
                ctx.startActivity(new Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION,
                        Uri.parse("package:" + ctx.getPackageName())).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            } catch (Exception ignored) { }
            fail(id, "Clark needs 'All files access'. I opened that screen on the phone: turn it on for Clark, then ask me again.");
            return false;
        }
        return true;
    }

    private static File folderFor(String path) {
        if (path == null || path.trim().isEmpty() || path.equals("/")) return Environment.getExternalStorageDirectory();
        File f = new File(path);
        return f.isAbsolute() ? f : new File(Environment.getExternalStorageDirectory(), path);
    }

    private void listFolder(String id, String path) {
        if (!fileAccess(id)) return;
        try {
            File folder = folderFor(path);
            File[] files = folder.listFiles();
            if (files == null) { fail(id, "I can't open that folder: " + folder.getPath()); return; }
            Arrays.sort(files, (x, y) -> x.getName().compareToIgnoreCase(y.getName()));
            JSONArray items = new JSONArray();
            for (File f : files) {
                if (items.length() >= 200) break;
                JSONObject row = new JSONObject();
                row.put("name", f.getName());
                row.put("folder", f.isDirectory());
                if (f.isFile()) row.put("bytes", f.length());
                items.put(row);
            }
            JSONObject out = new JSONObject();
            out.put("path", folder.getPath());
            out.put("items", items);
            reply(id, true, out);
        } catch (Exception e) {
            fail(id, "Couldn't list the folder: " + e.getMessage());
        }
    }

    private void findFiles(final String id, final String name, final String folder) {
        if (!fileAccess(id)) return;
        new Thread(() -> {
            try {
                String wanted = name.trim().toLowerCase(Locale.ROOT);
                JSONArray found = new JSONArray();
                ArrayList<File> queue = new ArrayList<>();
                queue.add(folderFor(folder));
                int visited = 0;
                while (!queue.isEmpty() && found.length() < 30 && visited < 20000) {
                    File dir = queue.remove(0);
                    File[] files = dir.listFiles();
                    if (files == null) continue;
                    for (File f : files) {
                        visited++;
                        if (f.getName().startsWith(".")) continue;
                        if (f.getName().toLowerCase(Locale.ROOT).contains(wanted)) {
                            JSONObject row = new JSONObject();
                            row.put("path", f.getPath());
                            row.put("folder", f.isDirectory());
                            if (f.isFile()) row.put("bytes", f.length());
                            found.put(row);
                            if (found.length() >= 30) break;
                        }
                        if (f.isDirectory() && !f.getPath().contains("/Android/data")) queue.add(f);
                    }
                }
                reply(id, true, found);
            } catch (Exception e) {
                fail(id, "The search failed: " + e.getMessage());
            }
        }).start();
    }

    /** Shows a file in the app that handles it (gallery, PDF viewer...), or a folder in the Files app. */
    private void openFile(final String id, final String path) {
        if (!fileAccess(id)) return;
        try {
            File f = folderFor(path);
            if (!f.exists()) { fail(id, "There is nothing at " + f.getPath()); return; }
            String root = Environment.getExternalStorageDirectory().getPath();
            if (f.isDirectory()) {
                String relative = f.getPath().startsWith(root) ? f.getPath().substring(root.length()).replaceFirst("^/", "") : "";
                Uri folder = Uri.parse("content://com.android.externalstorage.documents/document/primary%3A" + Uri.encode(relative));
                Intent view = new Intent(Intent.ACTION_VIEW).setDataAndType(folder, "vnd.android.document/directory");
                startOrFail(id, view, "opened the folder", "No Files app could open that folder.");
                return;
            }
            Uri uri = null;
            try (Cursor c = ctx.getContentResolver().query(MediaStore.Files.getContentUri("external"),
                    new String[]{MediaStore.Files.FileColumns._ID}, MediaStore.Files.FileColumns.DATA + "=?",
                    new String[]{f.getPath()}, null)) {
                if (c != null && c.moveToFirst()) uri = ContentUris.withAppendedId(MediaStore.Files.getContentUri("external"), c.getLong(0));
            }
            if (uri == null) { fail(id, "The phone hasn't indexed that file yet, so I can't open it. Try a photo, video, PDF or document in a normal folder."); return; }
            String extension = MimeTypeMap.getFileExtensionFromUrl(Uri.fromFile(f).toString());
            String mime = extension == null ? null : MimeTypeMap.getSingleton().getMimeTypeFromExtension(extension.toLowerCase(Locale.ROOT));
            Intent view = new Intent(Intent.ACTION_VIEW).setDataAndType(uri, mime == null ? "*/*" : mime)
                    .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
            startOrFail(id, view, "opened " + f.getName(), "No app on the phone can open this kind of file.");
        } catch (Exception e) {
            fail(id, "Couldn't open it: " + e.getMessage());
        }
    }

    /** A text file's words, or a picture or document's bytes for Clark to look at (up to 4 MB). */
    private void readFile(final String id, final String path) {
        if (!fileAccess(id)) return;
        new Thread(() -> {
            try {
                File f = folderFor(path);
                if (!f.isFile()) { fail(id, "There is no file at " + f.getPath()); return; }
                if (f.length() > 4L * 1024 * 1024) { fail(id, "That file is larger than 4 MB, which is too big for me to read."); return; }
                byte[] data = new byte[(int) f.length()];
                try (InputStream in = new FileInputStream(f)) {
                    int off = 0, n;
                    while (off < data.length && (n = in.read(data, off, data.length - off)) > 0) off += n;
                }
                String lower = f.getName().toLowerCase(Locale.ROOT);
                JSONObject out = new JSONObject();
                out.put("name", f.getName());
                String[] textual = {".txt", ".md", ".csv", ".json", ".log", ".xml", ".html", ".htm", ".py", ".js", ".java", ".kt", ".ini", ".yml", ".yaml", ".srt", ".vcf"};
                boolean text = false;
                for (String ext : textual) if (lower.endsWith(ext)) text = true;
                if (text) {
                    out.put("text", new String(data, "UTF-8"));
                } else {
                    String mime = lower.endsWith(".pdf") ? "application/pdf" : lower.endsWith(".png") ? "image/png"
                            : lower.endsWith(".webp") ? "image/webp" : lower.endsWith(".mp3") ? "audio/mpeg"
                            : lower.endsWith(".wav") ? "audio/wav" : "image/jpeg";
                    out.put("mime", mime);
                    out.put("base64", Base64.encodeToString(data, Base64.NO_WRAP));
                }
                reply(id, true, out);
            } catch (Exception e) {
                fail(id, "Couldn't read the file: " + e.getMessage());
            }
        }).start();
    }

    // ---------------------------------------------------------------- the screen (accessibility)

    private interface WithAccess { void run(ClarkAccess access); }

    /** Runs the step if the person has turned Clark on under Accessibility; otherwise opens that screen. */
    private void needAccess(String id, WithAccess step) {
        ClarkAccess access = ClarkAccess.get();
        if (access == null) {
            try {
                ctx.startActivity(new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            } catch (Exception ignored) { }
            fail(id, "Clark needs to be turned on under Accessibility to use the screen. I opened that screen: "
                    + "find Clark, switch it on, then ask me again.");
            return;
        }
        step.run(access);
    }

    private void screenText(String id) {
        needAccess(id, access -> {
            try { reply(id, true, access.screenText()); } catch (Exception e) { fail(id, "Couldn't read the screen: " + e.getMessage()); }
        });
    }

    private void screenshot(String id) {
        needAccess(id, access -> access.screenshot((ok, data) -> reply(id, ok, data)));
    }
    private void openSettings(String id, String page) {
        String action = page == null || page.isEmpty() ? Settings.ACTION_SETTINGS : page;
        startOrFail(id, new Intent(action), "opened", "This phone has no such settings page.");
    }

    private void whatsapp(String id, String phone, String text) throws Exception {
        String number = digits(phone).replace("+", "");
        Uri uri = Uri.parse("whatsapp://send?phone=" + number + "&text=" + URLEncoder.encode(text, "UTF-8"));
        Intent direct = new Intent(Intent.ACTION_VIEW, uri);
        direct.setPackage("com.whatsapp");
        direct.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        try {
            ctx.startActivity(direct);
            reply(id, true, "chat opened");
        } catch (ActivityNotFoundException e) {
            Uri web = Uri.parse("https://wa.me/" + number + "?text=" + URLEncoder.encode(text, "UTF-8"));
            startOrFail(id, new Intent(Intent.ACTION_VIEW, web), "chat opened", "WhatsApp isn't installed.");
        }
    }

    private void sms(final String id, final String phone, final String text) {
        withPermission(id, Manifest.permission.SEND_SMS, "sending messages", () -> {
            try {
                SmsManager manager = ctx.getSystemService(SmsManager.class);
                ArrayList<String> parts = manager.divideMessage(text);
                manager.sendMultipartTextMessage(digits(phone), null, parts, null, null);
                reply(id, true, "sent");
            } catch (Exception e) {
                fail(id, "The message couldn't be sent: " + e.getMessage());
            }
        });
    }

    private void call(final String id, final String phone) {
        final Uri uri = Uri.parse("tel:" + Uri.encode(digits(phone)));
        withPermission(id, Manifest.permission.CALL_PHONE, "making calls", () ->
                startOrFail(id, new Intent(Intent.ACTION_CALL, uri), "calling", "This phone can't make calls."));
    }

    private void contacts(final String id) {
        withPermission(id, Manifest.permission.READ_CONTACTS, "reading contacts", () -> {
            JSONArray list = new JSONArray();
            try (Cursor c = ctx.getContentResolver().query(ContactsContract.CommonDataKinds.Phone.CONTENT_URI,
                    new String[]{ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME,
                            ContactsContract.CommonDataKinds.Phone.NUMBER},
                    null, null, ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME + " ASC")) {
                while (c != null && c.moveToNext() && list.length() < 2000) {
                    JSONObject row = new JSONObject();
                    row.put("name", c.getString(0));
                    row.put("number", c.getString(1));
                    list.put(row);
                }
                reply(id, true, list);
            } catch (Exception e) {
                fail(id, "Couldn't read the contacts: " + e.getMessage());
            }
        });
    }

    private void battery(String id) throws Exception {
        Intent status = ctx.registerReceiver(null, new android.content.IntentFilter(Intent.ACTION_BATTERY_CHANGED));
        int level = status == null ? -1 : status.getIntExtra(BatteryManager.EXTRA_LEVEL, -1);
        int scale = status == null ? 100 : status.getIntExtra(BatteryManager.EXTRA_SCALE, 100);
        int plugged = status == null ? 0 : status.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0);
        JSONObject out = new JSONObject();
        out.put("percent", level < 0 ? JSONObject.NULL : Math.round(level * 100f / scale));
        out.put("charging", plugged != 0);
        reply(id, true, out);
    }

    private void location(final String id) {
        withPermission(id, Manifest.permission.ACCESS_FINE_LOCATION, "finding where you are", () -> {
            try {
                LocationManager manager = (LocationManager) ctx.getSystemService(Context.LOCATION_SERVICE);
                Location best = null;
                for (String provider : manager.getProviders(true)) {
                    Location l = manager.getLastKnownLocation(provider);
                    if (l != null && (best == null || l.getTime() > best.getTime())) best = l;
                }
                if (best == null) { fail(id, "No location yet. Turn on location and try again."); return; }
                JSONObject out = new JSONObject();
                out.put("latitude", best.getLatitude());
                out.put("longitude", best.getLongitude());
                out.put("accuracy_m", Math.round(best.getAccuracy()));
                reply(id, true, out);
            } catch (Exception e) {
                fail(id, "Couldn't get the location: " + e.getMessage());
            }
        });
    }

    private void torch(String id, boolean on) {
        try {
            CameraManager manager = (CameraManager) ctx.getSystemService(Context.CAMERA_SERVICE);
            for (String camera : manager.getCameraIdList()) {
                Boolean flash = manager.getCameraCharacteristics(camera)
                        .get(android.hardware.camera2.CameraCharacteristics.FLASH_INFO_AVAILABLE);
                if (Boolean.TRUE.equals(flash)) {
                    manager.setTorchMode(camera, on);
                    reply(id, true, on ? "on" : "off");
                    return;
                }
            }
            fail(id, "This phone has no flashlight.");
        } catch (Exception e) {
            fail(id, "The flashlight didn't respond: " + e.getMessage());
        }
    }

    private void volume(String id, int level) {
        AudioManager audio = (AudioManager) ctx.getSystemService(Context.AUDIO_SERVICE);
        int max = audio.getStreamMaxVolume(AudioManager.STREAM_MUSIC);
        int scaled = Math.round(Math.max(0, Math.min(15, level)) * max / 15f);
        audio.setStreamVolume(AudioManager.STREAM_MUSIC, scaled, 0);
        reply(id, true, "set");
    }

    private void notifyUser(final String id, final String title, final String text) {
        if (Build.VERSION.SDK_INT >= 33
                && ctx.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            withPermission(id, Manifest.permission.POST_NOTIFICATIONS, "showing notifications",
                    () -> notifyUser(id, title, text));
            return;
        }
        NotificationManager manager = (NotificationManager) ctx.getSystemService(Context.NOTIFICATION_SERVICE);
        manager.createNotificationChannel(new NotificationChannel("clark", "Clark", NotificationManager.IMPORTANCE_DEFAULT));
        android.app.Notification note = new android.app.Notification.Builder(ctx, "clark")
                .setSmallIcon(android.R.drawable.ic_dialog_info)
                .setContentTitle(title)
                .setContentText(text)
                .setStyle(new android.app.Notification.BigTextStyle().bigText(text))
                .setAutoCancel(true)
                .build();
        manager.notify((int) (System.currentTimeMillis() & 0xfffffff), note);
        reply(id, true, "shown");
    }

    private void clipboardGet(String id) {
        ClipboardManager clip = (ClipboardManager) ctx.getSystemService(Context.CLIPBOARD_SERVICE);
        ClipData data = clip.getPrimaryClip();
        String text = "";
        if (data != null && data.getItemCount() > 0 && data.getItemAt(0).getText() != null) {
            text = data.getItemAt(0).getText().toString();
        }
        reply(id, true, text);
    }

    private void clipboardSet(String id, String text) {
        ClipboardManager clip = (ClipboardManager) ctx.getSystemService(Context.CLIPBOARD_SERVICE);
        clip.setPrimaryClip(ClipData.newPlainText("Clark", text));
        reply(id, true, "copied");
    }

    private void alarm(String id, int hour, int minute, String label) {
        Intent intent = new Intent(AlarmClock.ACTION_SET_ALARM)
                .putExtra(AlarmClock.EXTRA_HOUR, hour)
                .putExtra(AlarmClock.EXTRA_MINUTES, minute)
                .putExtra(AlarmClock.EXTRA_MESSAGE, label)
                .putExtra(AlarmClock.EXTRA_SKIP_UI, true);
        startOrFail(id, intent, "set", "No clock app on the phone could set the alarm.");
    }

    private void navigate(String id, String place) throws Exception {
        Uri uri = Uri.parse("geo:0,0?q=" + URLEncoder.encode(place, "UTF-8"));
        startOrFail(id, new Intent(Intent.ACTION_VIEW, uri), "opened maps", "No maps app on the phone.");
    }

}
