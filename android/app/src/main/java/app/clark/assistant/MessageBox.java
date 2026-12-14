package app.clark.assistant;

import android.content.Context;
import android.graphics.Color;
import android.graphics.PixelFormat;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.Handler;
import android.text.TextUtils;
import android.util.DisplayMetrics;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.widget.LinearLayout;
import android.widget.TextView;

/** The small chat card that appears beside the floating ball: what you said and what Clark answers. */
public class MessageBox {

    private final Context context;
    private final WindowManager windows;
    private final Handler main;
    private final float density;

    private LinearLayout card;
    private TextView youLine, clarkLine;
    private WindowManager.LayoutParams params;
    private boolean attached = false;
    private final Runnable hide = this::dismiss;

    public MessageBox(Context context, WindowManager windows, Handler main) {
        this.context = context;
        this.windows = windows;
        this.main = main;
        this.density = context.getResources().getDisplayMetrics().density;
    }

    private int dp(float value) { return Math.round(value * density); }

    private TextView text(float size, int colour, int style) {
        TextView view = new TextView(context);
        view.setTextSize(size);
        view.setTextColor(colour);
        view.setTypeface(Typeface.DEFAULT, style);
        view.setLineSpacing(0, 1.12f);
        return view;
    }

    private void build() {
        card = new LinearLayout(context);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setPadding(dp(16), dp(12), dp(16), dp(14));
        GradientDrawable background = new GradientDrawable(GradientDrawable.Orientation.TL_BR,
                new int[]{0xF4081428, 0xF40F2C5C});
        background.setCornerRadius(dp(22));
        background.setStroke(dp(1.5f), 0xFF2F7BFF);
        card.setBackground(background);
        card.setElevation(dp(14));

        LinearLayout header = new LinearLayout(context);
        header.setOrientation(LinearLayout.HORIZONTAL);
        header.setGravity(Gravity.CENTER_VERTICAL);
        View dot = new View(context);
        GradientDrawable glow = new GradientDrawable();
        glow.setShape(GradientDrawable.OVAL);
        glow.setColor(0xFF5CD6FF);
        dot.setBackground(glow);
        header.addView(dot, new LinearLayout.LayoutParams(dp(8), dp(8)));
        TextView title = text(11, 0xFF5CD6FF, Typeface.BOLD);
        title.setText("CLARK");
        title.setLetterSpacing(0.22f);
        LinearLayout.LayoutParams titleParams = new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f);
        titleParams.leftMargin = dp(8);
        header.addView(title, titleParams);
        TextView close = text(20, 0xFF9CC2FF, Typeface.NORMAL);
        close.setText("×");
        close.setPadding(dp(10), 0, 0, 0);
        close.setOnClickListener(v -> dismiss());
        header.addView(close);
        card.addView(header);

        youLine = text(13, 0xFF9CC2FF, Typeface.ITALIC);
        youLine.setMaxLines(3);
        youLine.setEllipsize(TextUtils.TruncateAt.END);
        LinearLayout.LayoutParams youParams = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        youParams.topMargin = dp(8);
        card.addView(youLine, youParams);

        clarkLine = text(15, Color.WHITE, Typeface.NORMAL);
        clarkLine.setMaxLines(9);
        clarkLine.setEllipsize(TextUtils.TruncateAt.END);
        LinearLayout.LayoutParams clarkParams = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        clarkParams.topMargin = dp(6);
        card.addView(clarkLine, clarkParams);
    }

    /** Shows (or updates) the card next to the ball. Empty {@code you} hides that line. */
    public void show(String you, String clark, int ballX, int ballY, int ballSize) {
        if (card == null) build();
        youLine.setText(you == null || you.isEmpty() ? "" : "You: " + you);
        youLine.setVisibility(you == null || you.isEmpty() ? View.GONE : View.VISIBLE);
        clarkLine.setText(clark == null ? "" : clark);

        DisplayMetrics screen = context.getResources().getDisplayMetrics();
        int width = Math.min(dp(340), Math.round(screen.widthPixels * 0.88f));
        card.measure(View.MeasureSpec.makeMeasureSpec(width, View.MeasureSpec.EXACTLY),
                View.MeasureSpec.makeMeasureSpec(0, View.MeasureSpec.UNSPECIFIED));
        int height = card.getMeasuredHeight();
        int x = Math.max(dp(8), Math.min(screen.widthPixels - width - dp(8), ballX + ballSize / 2 - width / 2));
        boolean below = ballY + ballSize + dp(8) + height < screen.heightPixels - dp(40);
        int y = below ? ballY + ballSize + dp(8) : Math.max(dp(30), ballY - height - dp(8));

        if (params == null) {
            params = new WindowManager.LayoutParams(width, WindowManager.LayoutParams.WRAP_CONTENT,
                    WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
                    WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE | WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS,
                    PixelFormat.TRANSLUCENT);
            params.gravity = Gravity.TOP | Gravity.START;
        }
        params.width = width;
        params.x = x;
        params.y = y;
        try {
            if (attached) {
                windows.updateViewLayout(card, params);
            } else {
                card.setAlpha(0f);
                card.setTranslationY(dp(10));
                windows.addView(card, params);
                attached = true;
                card.animate().alpha(1f).translationY(0f).setDuration(180).start();
            }
        } catch (RuntimeException e) {
            attached = false;
            return;
        }
        main.removeCallbacks(hide);
        main.postDelayed(hide, 11000);
    }

    public void dismiss() {
        main.removeCallbacks(hide);
        if (attached && card != null) {
            try { windows.removeView(card); } catch (RuntimeException ignored) { }
        }
        attached = false;
    }
}
