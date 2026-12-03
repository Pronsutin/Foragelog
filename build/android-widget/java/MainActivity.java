package io.github.pronsutin.foragelog;

import android.os.Bundle;

import com.getcapacitor.BridgeActivity;

public class MainActivity extends BridgeActivity {
    @Override
    public void onCreate(Bundle savedInstanceState) {
        registerPlugin(ForageWidgetPlugin.class);
        super.onCreate(savedInstanceState);
    }
}
