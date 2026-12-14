package app.clark.assistant;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.RadialGradient;
import android.graphics.Shader;
import android.view.View;

import java.util.ArrayList;
import java.util.Random;

/** The Clark ball: a sphere of hexagon tiles with two round hexagon eyes that look around and blink. */
public class BallView extends View {

    private static final double CELL = 0.118;
    private static final double S3 = Math.sqrt(3);

    private final ArrayList<double[]> tiles = new ArrayList<>();
    private final ArrayList<double[]> eyeTiles = new ArrayList<>();
    private final Paint fill = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint line = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Random random = new Random();

    private double eyeX, eyeY, gazeX, gazeY, targetX, targetY, open = 1;
    private long nextWander, nextBlink = 2000, blinkUntil, last;
    private boolean started;
    private boolean active;

    /** Glows while Clark is listening or working. */
    public void setActive(boolean on) { active = on; invalidate(); }

    public BallView(Context context) {
        super(context);
        int span = (int) (1.3 / (CELL * 1.5)) + 2;
        for (int q = -span; q <= span; q++) {
            for (int row = -span * 2; row <= span * 2; row++) {
                double cx = 1.5 * CELL * q, cy = S3 * CELL * (row + q / 2.0);
                if (Math.hypot(cx, cy) <= 1 + CELL) {
                    tiles.add(new double[]{cx, cy});
                    if (Math.hypot(cx + 6 * CELL, cy) <= 1 + CELL) eyeTiles.add(new double[]{cx, cy});
                }
            }
        }
        line.setStyle(Paint.Style.STROKE);
        line.setColor(0xFF080C1E);
        setLayerType(LAYER_TYPE_HARDWARE, null);
    }

    /** Bends a flat map point onto the front of a sphere. Returns {x, y, nx, ny, nz}. */
    private static double[] project(double x, double y, double radius) {
        double r = Math.hypot(x, y);
        if (r < 1e-9) return new double[]{radius, radius, 0, 0, 1};
        double dx = x / r, dy = y / r, c = Math.min(r, 1);
        double rho = c * Math.sqrt(2) * Math.sqrt(1 - c * c / 2);
        return new double[]{radius + radius * rho * dx * 0.995, radius + radius * rho * dy * 0.995,
                dx * rho, dy * rho, 1 - c * c};
    }

    private Path tile(double cx, double cy, double radius, double scale, double squash, double mx, double my) {
        Path path = new Path();
        for (int k = 0; k < 6; k++) {
            double a = Math.PI / 3 * k;
            double[] p = project(cx + CELL * Math.cos(a), cy + CELL * Math.sin(a), radius);
            float x = (float) (mx + (p[0] - mx) * scale), y = (float) (my + (p[1] - my) * scale * squash);
            if (k == 0) path.moveTo(x, y); else path.lineTo(x, y);
        }
        path.close();
        return path;
    }

    private double[] eyeBase(double gx, double gy) {
        double tx = -3 * CELL + gx * 0.15, ty = -0.12 + gy * 0.2, best = 9;
        double[] pick = eyeTiles.get(0);
        for (double[] c : eyeTiles) {
            double d = Math.hypot(c[0] - tx, c[1] - ty);
            if (d < best) { best = d; pick = c; }
        }
        return pick;
    }

    @Override
    protected void onDraw(Canvas canvas) {
        long now = System.currentTimeMillis();
        double dt = last == 0 ? 0.03 : Math.min(0.1, (now - last) / 1000.0);
        last = now;
        if (now >= nextWander) {
            targetX = random.nextDouble() * 2 - 1;
            targetY = random.nextDouble() * 1.4 - 0.7;
            nextWander = now + 700 + random.nextInt(1300);
        }
        gazeX += (targetX - gazeX) * 0.2;
        gazeY += (targetY - gazeY) * 0.2;
        if (now >= nextBlink) { blinkUntil = now + 120; nextBlink = now + 2500 + random.nextInt(3500); }
        double[] base = eyeBase(gazeX, gazeY);
        if (!started) { eyeX = base[0]; eyeY = base[1]; started = true; }
        double mix = 1 - Math.exp(-30 * dt);
        eyeX += (base[0] - eyeX) * mix;
        eyeY += (base[1] - eyeY) * mix;
        open += ((now < blinkUntil ? 0.08 : 1.0) - open) * (1 - Math.exp(-30 * dt));

        float size = Math.min(getWidth(), getHeight());
        double radius = size / 2.0;
        line.setStrokeWidth(Math.max(1f, size / 150f));

        fill.setStyle(Paint.Style.FILL);
        fill.setColor(0xFF0B1230);
        canvas.drawCircle((float) radius, (float) radius, (float) radius, fill);
        canvas.save();
        Path clip = new Path();
        clip.addCircle((float) radius, (float) radius, (float) radius - 1f, Path.Direction.CW);
        canvas.clipPath(clip);

        double[] light = {-0.42, -0.5, 0.76};
        double norm = Math.sqrt(light[0] * light[0] + light[1] * light[1] + light[2] * light[2]);
        float[] hsv = new float[3];
        for (double[] t : tiles) {
            double[] n = project(t[0], t[1], radius);
            double shade = Math.max(0, (n[2] * light[0] + n[3] * light[1] + n[4] * light[2]) / norm);
            double drift = Math.max(0, Math.min(1, (t[0] - t[1] + 1.4) / 2.8));
            hsv[0] = (float) (((214 + 85 * drift - 35) % 360 + 360) % 360);
            hsv[1] = 0.62f;
            hsv[2] = (float) Math.min(1.0, (0.30 + 0.40 * shade + 0.06 * (1 - Math.hypot(t[0], t[1]))) * 1.25);
            fill.setColor(android.graphics.Color.HSVToColor(hsv));
            Path p = tile(t[0], t[1], radius, 1, 1, 0, 0);
            canvas.drawPath(p, fill);
            canvas.drawPath(p, line);
        }
        fill.setShader(new RadialGradient((float) (radius * 0.7), (float) (radius * 0.5), (float) (radius * 0.6),
                0x52FFFFFF, 0x00FFFFFF, Shader.TileMode.CLAMP));
        canvas.drawRect(0, 0, size, size, fill);
        fill.setShader(new RadialGradient((float) radius, (float) radius, (float) radius,
                new int[]{0x00000014, 0x00000014, 0x73000014}, new float[]{0f, 0.7f, 1f}, Shader.TileMode.CLAMP));
        canvas.drawRect(0, 0, size, size, fill);
        fill.setShader(null);
        canvas.restore();

        double step = S3 * CELL;
        double[][] offsets = {{0, 0}, {0, step}, {0, -step}, {1.5 * CELL, step / 2}, {1.5 * CELL, -step / 2},
                {-1.5 * CELL, step / 2}, {-1.5 * CELL, -step / 2}};
        fill.setColor(0xFFF4FCFF);
        fill.setStyle(Paint.Style.FILL);
        line.setColor(0xFF02081C);
        line.setStrokeWidth(Math.max(1.5f, size / 120f));
        for (double bx : new double[]{eyeX, eyeX + 6 * CELL}) {
            double sx = 0, sy = 0;
            for (double[] o : offsets) {
                double[] c = project(bx + o[0], eyeY + o[1], radius);
                sx += c[0]; sy += c[1];
            }
            double mx = sx / offsets.length, my = sy / offsets.length;
            for (double[] o : offsets) {
                Path p = tile(bx + o[0], eyeY + o[1], radius, 1, Math.max(0.06, open), mx, my);
                canvas.drawPath(p, fill);
                canvas.drawPath(p, line);
            }
        }
        if (active) {
            Paint ring = new Paint(Paint.ANTI_ALIAS_FLAG);
            ring.setStyle(Paint.Style.STROKE);
            ring.setColor(0xFF5CD6FF);
            ring.setStrokeWidth(Math.max(3f, size / 18f));
            canvas.drawCircle((float) radius, (float) radius, (float) radius - ring.getStrokeWidth() / 2, ring);
        }
        line.setColor(0xFF080C1E);
        postInvalidateDelayed(33);
    }
}
