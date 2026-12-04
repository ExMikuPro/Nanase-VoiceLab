#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."

APP_NAME="Nanase VoiceLab"
BUNDLE="dist/${APP_NAME}.app"
CONTENTS="${BUNDLE}/Contents"
MACOS="${CONTENTS}/MacOS"
RESOURCES="${CONTENTS}/Resources"
WORKSPACE="${RESOURCES}/workspace"
ICON="electron/build/icon.png"

[[ "$(uname -sm)" == "Darwin arm64" ]] || { echo '需要 Apple Silicon macOS 环境打包。' >&2; exit 1; }
command -v swiftc >/dev/null || { echo '缺少 swiftc（请安装 Xcode Command Line Tools）。' >&2; exit 1; }
[[ -s "$ICON" ]] || { echo "缺少应用图标：$ICON" >&2; exit 1; }

rm -rf "$BUNDLE"
mkdir -p "$MACOS" "$WORKSPACE"

echo "1/3 · 编译原生 WKWebView 启动器…"
swiftc -O \
  -framework Cocoa \
  -framework WebKit \
  scripts/macos_app/main.swift \
  -o "${MACOS}/NanaseVoiceLab"

echo "2/3 · 写入 Info.plist 与图标…"
cat > "${CONTENTS}/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key>
  <string>zh_CN</string>
  <key>CFBundleExecutable</key>
  <string>NanaseVoiceLab</string>
  <key>CFBundleIdentifier</key>
  <string>com.miokobo.nanase-voicelab</string>
  <key>CFBundleInfoDictionaryVersion</key>
  <string>6.0</string>
  <key>CFBundleName</key>
  <string>Nanase VoiceLab</string>
  <key>CFBundleDisplayName</key>
  <string>Nanase VoiceLab</string>
  <key>CFBundleIconFile</key>
  <string>AppIcon.icns</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleShortVersionString</key>
  <string>0.1.0</string>
  <key>CFBundleVersion</key>
  <string>1</string>
  <key>LSMinimumSystemVersion</key>
  <string>14.0</string>
  <key>NSHighResolutionCapable</key>
  <true/>
  <key>NSAppTransportSecurity</key>
  <dict>
    <key>NSAllowsLocalNetworking</key>
    <true/>
  </dict>
</dict>
</plist>
PLIST

ICON_WORK="$(mktemp -d)"
trap 'rm -rf "$ICON_WORK"' EXIT
ICONSET="$ICON_WORK/AppIcon.iconset"
mkdir -p "$ICONSET"
for size in 16 32 128 256 512; do
  retina=$((size * 2))
  sips -z "$size" "$size" "$ICON" --out "$ICONSET/icon_${size}x${size}.png" >/dev/null
  sips -z "$retina" "$retina" "$ICON" --out "$ICONSET/icon_${size}x${size}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "${RESOURCES}/AppIcon.icns"

echo "3/3 · 复制轻量源码载荷（不包含 .venv / 模型 / outputs）…"
rsync -a \
  --exclude '__pycache__' \
  --exclude '.DS_Store' \
  app/ "${WORKSPACE}/app/"
for example in \
  haruka/voice_profile.json shione/voice_profile.json \
  mandarin-auditions.json natural-mandarin.json \
  sweet-girl/reference.txt; do
  mkdir -p "${WORKSPACE}/characters/$(dirname "$example")"
  cp "characters/$example" "${WORKSPACE}/characters/$example"
done
rsync -a \
  --exclude '__pycache__' \
  --exclude '.DS_Store' \
  --exclude 'macos_app' \
  scripts/ "${WORKSPACE}/scripts/"
cp models.json pyproject.toml uv.lock "${WORKSPACE}/"

codesign --force --deep --sign - "$BUNDLE" >/dev/null 2>&1 || true

SIZE=$(du -sh "$BUNDLE" | awk '{print $1}')
echo "打包完成：${BUNDLE}（体积：${SIZE}）"
echo "首次双击启动时将自动下载 uv、Python 3.12 与依赖到 ~/Library/Application Support/NanaseVoiceLab。"
