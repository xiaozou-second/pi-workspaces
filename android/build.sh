#!/usr/bin/env bash
# Build a minimal WebView APK with the Android SDK directly (no Gradle).
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
sdk=${ANDROID_SDK_ROOT:-${ANDROID_HOME:-}}
if [ -z "$sdk" ]; then
  for cand in /e/dev/AndroidSDK "$LOCALAPPDATA/Android/Sdk" "$HOME/Android/Sdk" /opt/android-sdk; do
    if [ -d "$cand" ]; then sdk=$cand; break; fi
  done
fi
[ -d "$sdk" ] || { echo "Android SDK 未找到，请设置 ANDROID_SDK_ROOT" >&2; exit 1; }

bt=""
for dir in $(ls -d "$sdk"/build-tools/*/ 2>/dev/null | sort -V); do
  if [ -x "$dir/aapt2" ] || [ -f "$dir/aapt2.exe" ]; then bt=$dir; fi
done
[ -n "$bt" ] || { echo "缺少 build-tools" >&2; exit 1; }
plat=""
for dir in $(ls -d "$sdk"/platforms/android-*/ 2>/dev/null | sort -V); do
  if [ -f "$dir/android.jar" ]; then plat=$dir; fi
done
[ -n "$plat" ] || { echo "缺少 platform android.jar" >&2; exit 1; }
jar="$plat/android.jar"
out="$here/build"
rm -rf "$out"
mkdir -p "$out/gen" "$out/classes" "$out/dex" "$out/res"

tool() {
  local name=$1
  if [ -f "$bt/$name.exe" ]; then echo "$bt/$name.exe"
  elif [ -f "$bt/$name.bat" ]; then echo "$bt/$name.bat"
  elif [ -x "$bt/$name" ]; then echo "$bt/$name"
  else echo "$name"; fi
}
aapt2=$(tool aapt2); d8=$(tool d8); zipalign=$(tool zipalign); apksigner=$(tool apksigner)

"$aapt2" compile --dir "$here/res" -o "$out/res/res.zip"
"$aapt2" link -o "$out/unsigned.apk" -I "$jar" \
  --manifest "$here/AndroidManifest.xml" \
  --min-sdk-version 24 --target-sdk-version 35 \
  --java "$out/gen" "$out/res/res.zip"

javac --release 8 -cp "$jar" -d "$out/classes" \
  $(find "$here/src" "$out/gen" -name '*.java')

"$d8" --lib "$jar" --min-api 24 --output "$out/dex" \
  $(find "$out/classes" -name '*.class')

py=python
(command -v python >/dev/null 2>&1) || py=python3
"$py" "$here/add_dex.py" "$out/unsigned.apk" "$out/dex/classes.dex"

"$zipalign" -f 4 "$out/unsigned.apk" "$out/aligned.apk"

ks="$here/debug.keystore"
if [ ! -f "$ks" ]; then
  keytool -genkeypair -keystore "$ks" -storepass android -keypass android \
    -alias androiddebugkey -keyalg RSA -keysize 2048 -validity 10000 \
    -dname "CN=Pi Remote Debug,O=Pi,C=CN" >/dev/null 2>&1
fi
"$apksigner" sign --ks "$ks" --ks-pass pass:android --key-pass pass:android \
  --v1-signing-enabled true --v2-signing-enabled true \
  --out "$here/pi-remote.apk" "$out/aligned.apk"
"$apksigner" verify "$here/pi-remote.apk"
echo "APK: $here/pi-remote.apk"
