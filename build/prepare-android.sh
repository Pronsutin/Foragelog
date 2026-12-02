#!/usr/bin/env bash
# Adjusts the generated Android project: permissions, version number, icons.
# Usage: build/prepare-android.sh <build-number>
set -euo pipefail
RUN="${1:-1}"
MAN=android/app/src/main/AndroidManifest.xml
GRADLE=android/app/build.gradle
RES=android/app/src/main/res

# GPS for the "Use my position" button
grep -q ACCESS_FINE_LOCATION "$MAN" || sed -i 's#</manifest>#    <uses-permission android:name="android.permission.ACCESS_COARSE_LOCATION" />\n    <uses-permission android:name="android.permission.ACCESS_FINE_LOCATION" />\n</manifest>#' "$MAN"
# the home sync server is plain http on the local network
grep -q usesCleartextTraffic "$MAN" || sed -i 's#<application#<application android:usesCleartextTraffic="true"#' "$MAN"

# every build gets a higher version so it installs over the previous one
sed -i -E "s/versionCode [0-9]+/versionCode ${RUN}/; s/versionName \"[^\"]*\"/versionName \"0.1.${RUN}\"/" "$GRADLE"

# app icon
# (icons and the signing key are stored base64-encoded so they can live in the repo as text)
for d in mdpi hdpi xhdpi xxhdpi xxxhdpi; do
  base64 -d "build/icons/ic_launcher-$d.png.b64" > "$RES/mipmap-$d/ic_launcher.png"
  base64 -d "build/icons/ic_launcher_round-$d.png.b64" > "$RES/mipmap-$d/ic_launcher_round.png"
done
rm -f "$RES"/mipmap-anydpi-v26/ic_launcher*.xml

echo "Prepared Android project, build $RUN"
grep -n "versionCode\|versionName" "$GRADLE"
