package app.clark.assistant;

import android.accessibilityservice.AccessibilityService;
import android.graphics.Bitmap;
import android.os.Build;
import android.os.Bundle;
import android.util.Base64;
import android.view.Display;
import android.view.accessibility.AccessibilityEvent;
import android.view.accessibility.AccessibilityNodeInfo;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.util.ArrayList;
import java.util.List;

/** Lets Clark see the screen and tap, type and scroll in other apps. Turned on by the person in Settings. */
public class ClarkAccess extends AccessibilityService {

    public interface Result { void done(boolean ok, Object data); }

    private static ClarkAccess instance;

    /** The running service, or null when the person has not turned it on. */
    public static ClarkAccess get() { return instance; }

    @Override protected void onServiceConnected() { instance = this; }
    @Override public void onAccessibilityEvent(AccessibilityEvent event) { }
    @Override public void onInterrupt() { }

    @Override
    public boolean onUnbind(android.content.Intent intent) {
        if (instance == this) instance = null;
        return super.onUnbind(intent);
    }

    // ---------------------------------------------------------------- reading

    /** Every piece of text on the screen, in reading order, with what can be tapped marked. */
    public JSONArray screenText() throws Exception {
        JSONArray lines = new JSONArray();
        AccessibilityNodeInfo root = getRootInActiveWindow();
        if (root == null) return lines;
        collect(root, lines, 0);
        return lines;
    }

    private void collect(AccessibilityNodeInfo node, JSONArray out, int depth) throws Exception {
        if (node == null || out.length() >= 400 || depth > 40) return;
        CharSequence text = node.getText(), description = node.getContentDescription();
        String label = text != null && text.length() > 0 ? text.toString()
                : description != null ? description.toString() : "";
        if (!label.isEmpty() && node.isVisibleToUser()) {
            JSONObject row = new JSONObject();
            row.put("text", label.length() > 200 ? label.substring(0, 200) : label);
            if (node.isClickable()) row.put("tappable", true);
            if (node.isEditable()) row.put("editable", true);
            out.put(row);
        }
        for (int i = 0; i < node.getChildCount(); i++) collect(node.getChild(i), out, depth + 1);
    }

    /** A screenshot as a JPEG (Android 11 and newer). */
    public void screenshot(final Result result) {
        if (Build.VERSION.SDK_INT < 30) { result.done(false, "Screenshots need Android 11 or newer."); return; }
        takeScreenshot(Display.DEFAULT_DISPLAY, getMainExecutor(), new TakeScreenshotCallback() {
            @Override
            public void onSuccess(ScreenshotResult shot) {
                try {
                    Bitmap hardware = Bitmap.wrapHardwareBuffer(shot.getHardwareBuffer(), shot.getColorSpace());
                    Bitmap soft = hardware.copy(Bitmap.Config.ARGB_8888, false);
                    shot.getHardwareBuffer().close();
                    int longest = Math.max(soft.getWidth(), soft.getHeight());
                    if (longest > 1280) {
                        float scale = 1280f / longest;
                        soft = Bitmap.createScaledBitmap(soft, Math.round(soft.getWidth() * scale),
                                Math.round(soft.getHeight() * scale), true);
                    }
                    ByteArrayOutputStream out = new ByteArrayOutputStream();
                    soft.compress(Bitmap.CompressFormat.JPEG, 80, out);
                    JSONObject json = new JSONObject();
                    json.put("base64", Base64.encodeToString(out.toByteArray(), Base64.NO_WRAP));
                    json.put("mime", "image/jpeg");
                    result.done(true, json);
                } catch (Exception e) {
                    result.done(false, "The screenshot failed: " + e.getMessage());
                }
            }

            @Override
            public void onFailure(int code) {
                result.done(false, "Android refused the screenshot (code " + code + "). Some screens, like banking apps, block it.");
            }
        });
    }

    // ---------------------------------------------------------------- acting

    private static void find(AccessibilityNodeInfo node, String wanted, List<AccessibilityNodeInfo> exact,
                             List<AccessibilityNodeInfo> partial, int depth) {
        if (node == null || depth > 40) return;
        CharSequence text = node.getText(), description = node.getContentDescription();
        for (CharSequence c : new CharSequence[]{text, description}) {
            if (c == null) continue;
            String s = c.toString().trim().toLowerCase();
            if (s.equals(wanted)) { exact.add(node); break; }
            if (!s.isEmpty() && s.contains(wanted)) { partial.add(node); break; }
        }
        for (int i = 0; i < node.getChildCount(); i++) find(node.getChild(i), wanted, exact, partial, depth + 1);
    }

    /** Taps the thing on screen with this label (or the nearest tappable part around it). */
    public boolean tap(String label) {
        AccessibilityNodeInfo root = getRootInActiveWindow();
        if (root == null || label == null || label.trim().isEmpty()) return false;
        List<AccessibilityNodeInfo> exact = new ArrayList<>(), partial = new ArrayList<>();
        find(root, label.trim().toLowerCase(), exact, partial, 0);
        List<AccessibilityNodeInfo> order = new ArrayList<>(exact);
        order.addAll(partial);
        for (AccessibilityNodeInfo node : order) {
            AccessibilityNodeInfo target = node;
            while (target != null && !target.isClickable()) target = target.getParent();
            if (target != null && target.performAction(AccessibilityNodeInfo.ACTION_CLICK)) return true;
        }
        return false;
    }

    /** Types into the field being edited. */
    public boolean type(String text, boolean append) {
        AccessibilityNodeInfo root = getRootInActiveWindow();
        if (root == null) return false;
        AccessibilityNodeInfo field = root.findFocus(AccessibilityNodeInfo.FOCUS_INPUT);
        if (field == null) field = firstEditable(root, 0);
        if (field == null) return false;
        String existing = append && field.getText() != null ? field.getText().toString() : "";
        Bundle args = new Bundle();
        args.putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, existing + text);
        return field.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args);
    }

    private AccessibilityNodeInfo firstEditable(AccessibilityNodeInfo node, int depth) {
        if (node == null || depth > 40) return null;
        if (node.isEditable() && node.isVisibleToUser()) return node;
        for (int i = 0; i < node.getChildCount(); i++) {
            AccessibilityNodeInfo found = firstEditable(node.getChild(i), depth + 1);
            if (found != null) return found;
        }
        return null;
    }

    public boolean press(String key) {
        switch (key == null ? "" : key.toLowerCase()) {
            case "back": return performGlobalAction(GLOBAL_ACTION_BACK);
            case "home": return performGlobalAction(GLOBAL_ACTION_HOME);
            case "recents": return performGlobalAction(GLOBAL_ACTION_RECENTS);
            case "notifications": return performGlobalAction(GLOBAL_ACTION_NOTIFICATIONS);
            default: return false;
        }
    }

    public boolean scroll(boolean down) {
        AccessibilityNodeInfo root = getRootInActiveWindow();
        AccessibilityNodeInfo box = scrollable(root, 0);
        if (box == null) return false;
        return box.performAction(down ? AccessibilityNodeInfo.ACTION_SCROLL_FORWARD
                : AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD);
    }

    private AccessibilityNodeInfo scrollable(AccessibilityNodeInfo node, int depth) {
        if (node == null || depth > 40) return null;
        if (node.isScrollable()) return node;
        for (int i = 0; i < node.getChildCount(); i++) {
            AccessibilityNodeInfo found = scrollable(node.getChild(i), depth + 1);
            if (found != null) return found;
        }
        return null;
    }
}
