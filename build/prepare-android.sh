#!/usr/bin/env bash
# Adjusts the generated Android project: permissions, version number, icons.
# Usage: build/prepare-android.sh <build-number> <version, e.g. 5.1>
set -euo pipefail
RUN="${1:-1}"
VER="${2:-0.$RUN}"
MAN=android/app/src/main/AndroidManifest.xml
GRADLE=android/app/build.gradle
RES=android/app/src/main/res

# GPS for the "Use my position" button
grep -q ACCESS_FINE_LOCATION "$MAN" || sed -i 's#</manifest>#    <uses-permission android:name="android.permission.ACCESS_COARSE_LOCATION" />\n    <uses-permission android:name="android.permission.ACCESS_FINE_LOCATION" />\n</manifest>#' "$MAN"
# the home sync server is plain http on the local network
grep -q usesCleartextTraffic "$MAN" || sed -i 's#<application#<application android:usesCleartextTraffic="true"#' "$MAN"

# every build gets a higher version so it installs over the previous one
sed -i -E "s/versionCode [0-9]+/versionCode ${RUN}/; s/versionName \"[^\"]*\"/versionName \"${VER}\"/" "$GRADLE"

# home-screen widget: Java code, layouts, and its entry in the manifest
JAVA=android/app/src/main/java/io/github/pronsutin/foragelog
mkdir -p "$JAVA"
cp build/android-widget/java/*.java "$JAVA/"
for d in layout xml drawable values; do
  mkdir -p "$RES/$d"
  cp build/android-widget/res/$d/*.xml "$RES/$d/"
done
grep -q ForageWidgetProvider "$MAN" || sed -i 's#</application>#    <receiver android:name=".ForageWidgetProvider" android:exported="false">\n            <intent-filter>\n                <action android:name="android.appwidget.action.APPWIDGET_UPDATE" />\n            </intent-filter>\n            <meta-data android:name="android.appwidget.provider" android:resource="@xml/forage_widget_info" />\n        </receiver>\n    </application>#' "$MAN"
grep -q ForageWidgetProvider "$MAN"

# sign every build with the key saved in the repo (build/forage.keystore, decoded by the workflow),
# so new versions install over old ones
cat >> "$GRADLE" <<'GRADLE_EOF'

android {
    signingConfigs {
        forage {
            storeFile file("${rootDir}/../build/forage.keystore")
            storePassword "android"
            keyAlias "androiddebugkey"
            keyPassword "android"
        }
    }
    buildTypes {
        debug { signingConfig signingConfigs.forage }
        release { signingConfig signingConfigs.forage }
    }
}
GRADLE_EOF

# tell the app which build it is, so it can notice newer releases
sed -i "s/^const BUILD = 0;/const BUILD = ${RUN};/; s/^const VERSION = '';/const VERSION = '${VER}';/" app/index.html
grep -q "^const VERSION = '${VER}';" app/index.html
grep -q "^const BUILD = ${RUN};" app/index.html

# app icon, drawn from the SVG files (needs rsvg-convert)
for pair in mdpi:48 hdpi:72 xhdpi:96 xxhdpi:144 xxxhdpi:192; do
  d=${pair%%:*}; px=${pair##*:}
  rsvg-convert -w "$px" -h "$px" app/icon.svg -o "$RES/mipmap-$d/ic_launcher.png"
  rsvg-convert -w "$px" -h "$px" build/icon-round.svg -o "$RES/mipmap-$d/ic_launcher_round.png"
done
rm -f "$RES"/mipmap-anydpi-v26/ic_launcher*.xml

echo "Prepared Android project, build $RUN"
grep -n "versionCode\|versionName" "$GRADLE"
