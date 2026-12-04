package io.github.pronsutin.foragelog;

import android.content.Context;
import android.content.SharedPreferences;

import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;

/** Lets the app hand its "Now" summary to the home-screen widget. */
@CapacitorPlugin(name = "ForageWidget")
public class ForageWidgetPlugin extends Plugin {
    @PluginMethod
    public void update(PluginCall call) {
        Context ctx = getContext();
        SharedPreferences.Editor e = ctx.getSharedPreferences(ForageWidgetProvider.PREFS, Context.MODE_PRIVATE).edit();
        String summary = call.getString("summary");
        if (summary != null) e.putString("summary", summary);
        e.putString("server", call.getString("server", ""));
        e.putString("token", call.getString("token", ""));
        e.putString("lang", call.getString("lang", "en"));
        e.apply();
        ForageWidgetProvider.renderAll(ctx);
        call.resolve();
    }
}
