#!/bin/bash
# dist/One More Line.app 을 처음부터 만든다. 아이콘만 바꿀 때도 다시 실행: scripts/make_app.sh [icon.png]
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
APP="$REPO/dist/One More Line.app"
ICON="${1:-$REPO/web/brand/icon-1024.png}"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT

if [ ! -f "$ICON" ]; then
  echo "아이콘 원본이 없어 임시 아이콘을 만듭니다."
  ICON="$TMP/temp.png"
  "$REPO/.venv/bin/python" - "$ICON" <<'PY'
import sys
from PIL import Image, ImageDraw, ImageFont
S=1024; im=Image.new("RGBA",(S,S),(0,0,0,0)); d=ImageDraw.Draw(im)
d.rounded_rectangle((60,60,S-60,S-60),radius=210,fill="#15181E")
try: f=ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc",420)
except Exception: f=ImageFont.load_default()
d.text((S/2,S/2),"1+",font=f,fill="white",anchor="mm")
im.save(sys.argv[1])
PY
fi

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cat > "$APP/Contents/MacOS/one-more-line" <<SH
#!/bin/bash
exec "$REPO/.venv/bin/python" "$REPO/scripts/app_launcher.py"
SH
chmod +x "$APP/Contents/MacOS/one-more-line"

cat > "$APP/Contents/Info.plist" <<'PL'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleName</key><string>One More Line</string>
<key>CFBundleDisplayName</key><string>One More Line</string>
<key>CFBundleIdentifier</key><string>app.onemoreline.shell</string>
<key>CFBundleExecutable</key><string>one-more-line</string>
<key>CFBundleIconFile</key><string>icon</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleVersion</key><string>1</string>
<key>CFBundleShortVersionString</key><string>1.0</string>
<key>LSMinimumSystemVersion</key><string>12.0</string>
<key>NSHighResolutionCapable</key><true/>
</dict></plist>
PL

IS="$TMP/icon.iconset"; mkdir "$IS"
for s in 16 32 128 256 512; do
  sips -z $s $s "$ICON" --out "$IS/icon_${s}x${s}.png" >/dev/null
  sips -z $((s*2)) $((s*2)) "$ICON" --out "$IS/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$IS" -o "$APP/Contents/Resources/icon.icns"
touch "$APP"
echo "built: $APP"
