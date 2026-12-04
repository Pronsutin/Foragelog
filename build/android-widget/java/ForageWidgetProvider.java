package io.github.pronsutin.foragelog;

import android.app.PendingIntent;
import android.appwidget.AppWidgetManager;
import android.appwidget.AppWidgetProvider;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.widget.RemoteViews;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

/**
 * Home-screen widget: the best bet in one line, or (when nothing is in season)
 * a slow slideshow of "next up" and what the log says about each species.
 * Data comes from the app (every time it is used) and, on home Wi-Fi, from the
 * home server's /api/widget about once an hour.
 */
public class ForageWidgetProvider extends AppWidgetProvider {
    static final String PREFS = "foragelog_widget";

    @Override
    public void onUpdate(Context context, AppWidgetManager manager, int[] ids) {
        render(context, manager, ids);
        final Context ctx = context.getApplicationContext();
        final PendingResult pending = goAsync();
        new Thread(() -> {
            try {
                if (fetchFromServer(ctx)) renderAll(ctx);
            } finally {
                pending.finish();
            }
        }).start();
    }

    static void renderAll(Context ctx) {
        AppWidgetManager m = AppWidgetManager.getInstance(ctx);
        render(ctx, m, m.getAppWidgetIds(new ComponentName(ctx, ForageWidgetProvider.class)));
    }

    /** Ask the home server for a fresh summary; quietly gives up when away from home. */
    static boolean fetchFromServer(Context ctx) {
        SharedPreferences p = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        String server = p.getString("server", "");
        if (server == null || server.isEmpty()) return false;
        HttpURLConnection c = null;
        try {
            c = (HttpURLConnection) new URL(server.replaceAll("/+$", "") + "/api/widget?bets=1&places=1&lang=" + p.getString("lang", "en")).openConnection();
            c.setConnectTimeout(4000);
            c.setReadTimeout(8000);
            c.setRequestProperty("X-Forage-Token", p.getString("token", ""));
            if (c.getResponseCode() != 200) return false;
            StringBuilder sb = new StringBuilder();
            try (BufferedReader r = new BufferedReader(new InputStreamReader(c.getInputStream(), StandardCharsets.UTF_8))) {
                String line;
                while ((line = r.readLine()) != null) sb.append(line);
            }
            new JSONObject(sb.toString()); // only keep it if it is valid
            p.edit().putString("summary", sb.toString()).apply();
            return true;
        } catch (Exception e) {
            return false;
        } finally {
            if (c != null) c.disconnect();
        }
    }

    static void render(Context ctx, AppWidgetManager manager, int[] ids) {
        if (ids == null || ids.length == 0) return;
        SharedPreferences prefs = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        String summary = prefs.getString("summary", null);
        boolean fi = "fi".equals(prefs.getString("lang", "en"));
        for (int id : ids) {
            RemoteViews views = new RemoteViews(ctx.getPackageName(), R.layout.forage_widget);
            views.removeAllViews(R.id.flipper);
            int added = 0;
            try {
                JSONObject j = new JSONObject(summary);
                JSONArray bets = j.optJSONArray("bets");
                if (bets != null && bets.length() > 0) {
                    JSONObject b = bets.getJSONObject(0);
                    String sub = b.optString("short", b.optString("why", ""));
                    views.addView(R.id.flipper, item(ctx, b.optString("color"), b.optString("species") + " · " + b.optString("place"), sub));
                    added++;
                } else if (j.optJSONArray("slides") != null && j.optJSONArray("slides").length() > 0) {
                    // off-season slideshow, already put in order by the app / server
                    JSONArray slides = j.getJSONArray("slides");
                    for (int i = 0; i < slides.length() && i < 40; i++) {
                        JSONObject s = slides.getJSONObject(i);
                        views.addView(R.id.flipper, item(ctx, s.optString("color"), s.optString("title"), s.optString("sub")));
                        added++;
                    }
                } else {
                    JSONObject n = j.optJSONObject("nextUp");
                    if (n != null) {
                        views.addView(R.id.flipper, item(ctx, n.optString("color"), (fi ? "Seuraavaksi: " : "Next up: ") + n.optString("species"),
                                fi ? "noin " + n.optString("from") + " alkaen · " + n.optInt("inDays") + " päivän päästä"
                                   : "from about " + n.optString("from") + " · in " + n.optInt("inDays") + " days"));
                        added++;
                    }
                    JSONArray prof = j.optJSONArray("profiles");
                    for (int i = 0; prof != null && i < prof.length(); i++) {
                        JSONObject s = prof.getJSONObject(i);
                        StringBuilder sub = new StringBuilder(s.optString("season"));
                        if (!s.optString("rain").isEmpty()) sub.append(" · ").append(s.optString("rain"));
                        if (!s.optString("temp").isEmpty()) sub.append(" · ").append(s.optString("temp"));
                        views.addView(R.id.flipper, item(ctx, s.optString("color"), s.optString("species"), sub.toString()));
                        added++;
                    }
                }
            } catch (Exception ignored) {
                // no summary yet
            }
            if (added == 0) {
                views.addView(R.id.flipper, item(ctx, "#e8a33d", fi ? "Sienikirja" : "Forage Log",
                        fi ? "Avaa sovellus kerran, niin tämä täyttyy" : "Open the app once to fill this widget"));
            }
            Intent open = new Intent(ctx, MainActivity.class);
            open.setFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP);
            PendingIntent pi = PendingIntent.getActivity(ctx, 0, open, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
            views.setOnClickPendingIntent(R.id.widget_root, pi);
            manager.updateAppWidget(id, views);
        }
    }

    static RemoteViews item(Context ctx, String color, String title, String sub) {
        RemoteViews r = new RemoteViews(ctx.getPackageName(), R.layout.forage_widget_item);
        r.setTextViewText(R.id.widget_title, title);
        r.setTextViewText(R.id.widget_sub, sub);
        int c;
        try {
            c = Color.parseColor(color);
        } catch (Exception e) {
            c = 0xFF888888;
        }
        r.setInt(R.id.widget_dot, "setColorFilter", c);
        return r;
    }
}
