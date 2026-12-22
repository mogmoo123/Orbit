#!/bin/bash
# Ubuntu/WSL, OpenJDK 17, aapt, platform 23, dalvik-exchange, zipalign and apksigner.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
sdk="${ORBIT_TOOLS_ROOT:-}"
if [[ -n "$sdk" ]]; then
  export LD_LIBRARY_PATH="$sdk/usr/lib/x86_64-linux-gnu/android:$sdk/usr/lib/x86_64-linux-gnu:$sdk/usr/lib/7zip:$sdk/usr/lib"
  export PATH="$sdk/usr/lib/jvm/java-17-openjdk-amd64/bin:$sdk/usr/bin:$PATH"
fi
platform="$sdk/usr/lib/android-sdk/platforms/android-23/android.jar"
jars="$sdk/usr/share/java"
out="$(mktemp -d /tmp/orbit-apk.XXXXXXXX)"
vault="$HOME/.local/share/orbit/android-signing"
mkdir -p "$out/res/drawable-xxxhdpi" "$out/classes" "$out/assets" release "$vault"
cp public/icon-192.png "$out/res/drawable-xxxhdpi/orbit.png"
# Optional private build. Never pass the origin to a tool on its command line.
python3 - "$out/assets" <<'PY'
import re
import sys
from pathlib import Path

source = Path(".check/android/origin.txt")
if source.is_symlink():
    sys.exit("Invalid Orbit origin file")
if source.exists():
    if not source.is_file() or source.stat().st_size > 270:
        sys.exit("Invalid Orbit origin file")
    value = source.read_bytes().removeprefix(b"\xef\xbb\xbf")
    label = rb"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    pattern = rb"https://(" + label + rb"\." + label + rb"\.ts\.net)/?(?:\r?\n)?"
    match = re.fullmatch(pattern, value, re.I)
    if not match:
        sys.exit("Expected one HTTPS Tailscale Serve origin")
    (Path(sys.argv[1]) / "origin.txt").write_bytes(b"https://" + match.group(1).lower())
PY
javac -encoding UTF-8 -source 8 -target 8 -bootclasspath "$platform" -d "$out/classes" android/src/OrbitActivity.java
java -cp "$jars/com.android.dx.jar" com.android.dx.command.Main --dex --min-sdk-version=24 --output="$out/classes.dex" "$out/classes"
aapt package -f -M android/AndroidManifest.xml -S "$out/res" -A "$out/assets" -I "$platform" -F "$out/base.apk"
(cd "$out" && aapt add base.apk classes.dex)
zipalign -f 4 "$out/base.apk" "$out/aligned.apk"
if [[ ! -e "$vault/app.p12" && ! -e "$vault/password" ]]; then
  python3 -c 'import secrets;print(secrets.token_urlsafe(36))' > "$vault/password"
  keytool -genkeypair -keystore "$vault/app.p12" -storepass:file "$vault/password" -alias orbit -storetype PKCS12 \
      -keyalg RSA -keysize 3072 -validity 10000 -dname "CN=Orbit Personal, OU=Orbit" -noprompt
fi
apk="release/Orbit-Android.apk"
java -jar "$jars/apksigner.jar" sign --ks "$vault/app.p12" --ks-pass "file:$vault/password" --ks-key-alias orbit --out "$apk" "$out/aligned.apk"
java -jar "$jars/apksigner.jar" verify --verbose "$apk"
zipalign -c 4 "$apk"
aapt dump badging "$apk" | grep -E "package:|sdkVersion:|targetSdkVersion:|launchable-activity"
ls -lh "$apk"
