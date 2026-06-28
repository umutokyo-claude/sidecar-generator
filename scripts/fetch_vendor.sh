#!/bin/bash
# fetch_vendor.sh — 同梱用 CLI バイナリ (exiftool / ffprobe / mediainfo) を
# 各配布元からダウンロードして vendor/ 配下に staging する.
#
# これらのバイナリは再配布制約 (GPL/Artistic 等) を避けるためリポジトリには
# コミットしない (.gitignore 済). ビルド時に本スクリプトで取得する.
# 取得元・バージョンは vendor/README.md と同期している. 既に staging 済みなら
# 何もしない (冪等). build.sh から自動で呼ばれる.

set -euo pipefail

cd "$(dirname "$0")/.."   # リポジトリルート (scripts/ の 1 つ上)

VENDOR="vendor"

# バージョン・取得元・SHA-256 (vendor/README.md と一致させること).
# exiftool は exiftool.org が旧版を残さないため、永続する GitHub タグ tarball を使う.
EXIFTOOL_VER="13.58"
EXIFTOOL_URL="https://github.com/exiftool/exiftool/archive/refs/tags/${EXIFTOOL_VER}.tar.gz"
EXIFTOOL_SHA256="34f8e52f5b11806eba1174601bf38801508d4f05f3fef2265b3ce8e1079007b5"
FFPROBE_URL="https://www.osxexperts.net/ffprobe71arm.zip"
FFPROBE_SHA256="156a2c4da546e7d86877dd204df026eeda79aee8a80af8f04cd00f9b02687aa0"
MEDIAINFO_VER="26.05"
MEDIAINFO_URL="https://mediaarea.net/download/binary/mediainfo/${MEDIAINFO_VER}/MediaInfo_CLI_${MEDIAINFO_VER}_Mac.dmg"
MEDIAINFO_SHA256="507605a7c8f1054a6996d99a4ef5b5a0711cfbf2f8ca2ef5161d6ee701ea8015"

# ダウンロードした成果物の SHA-256 を照合する (配布元の改ざん・中身すり替えの検知).
verify_sha256() {
  local file="$1" expected="$2" got
  got="$(shasum -a 256 "$file" | awk '{print $1}')"
  if [ "$got" != "$expected" ]; then
    echo "[fetch_vendor] SHA-256 不一致のため中断: $file" >&2
    echo "  expected: $expected" >&2
    echo "  actual:   $got" >&2
    exit 1
  fi
}

# staging 先 (build.sh / sidecar_generator.spec が参照するレイアウト).
EXIFTOOL_BIN="$VENDOR/exiftool/exiftool"
FFPROBE_BIN="$VENDOR/ffprobe"
MEDIAINFO_BIN="$VENDOR/mediainfo/mediainfo"

need_any=0
[ -f "$EXIFTOOL_BIN" ]  || need_any=1
[ -f "$FFPROBE_BIN" ]   || need_any=1
[ -f "$MEDIAINFO_BIN" ] || need_any=1
if [ "$need_any" -eq 0 ]; then
  echo "[fetch_vendor] vendor バイナリは staging 済み. スキップ."
  exit 0
fi

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

# ---------- ExifTool ----------
if [ ! -f "$EXIFTOOL_BIN" ]; then
  echo "[fetch_vendor] ExifTool ${EXIFTOOL_VER} を取得..."
  curl -fSL "$EXIFTOOL_URL" -o "$TMP/exiftool.tar.gz"
  verify_sha256 "$TMP/exiftool.tar.gz" "$EXIFTOOL_SHA256"
  tar xzf "$TMP/exiftool.tar.gz" -C "$TMP"
  mkdir -p "$VENDOR/exiftool"
  cp "$TMP/exiftool-${EXIFTOOL_VER}/exiftool" "$EXIFTOOL_BIN"
  cp -R "$TMP/exiftool-${EXIFTOOL_VER}/lib"   "$VENDOR/exiftool/lib"
  chmod +x "$EXIFTOOL_BIN"
fi

# ---------- ffprobe ----------
if [ ! -f "$FFPROBE_BIN" ]; then
  echo "[fetch_vendor] ffprobe (arm64) を取得..."
  curl -fSL "$FFPROBE_URL" -o "$TMP/ffprobe.zip"
  verify_sha256 "$TMP/ffprobe.zip" "$FFPROBE_SHA256"
  unzip -o -q "$TMP/ffprobe.zip" -d "$TMP/ffprobe_extract"
  src="$(find "$TMP/ffprobe_extract" -type f -name ffprobe | head -1)"
  [ -n "$src" ] || { echo "[fetch_vendor] zip 内に ffprobe が見つかりません" >&2; exit 1; }
  mkdir -p "$VENDOR"
  cp "$src" "$FFPROBE_BIN"
  chmod +x "$FFPROBE_BIN"
fi

# ---------- MediaInfo ----------
if [ ! -f "$MEDIAINFO_BIN" ]; then
  echo "[fetch_vendor] MediaInfo ${MEDIAINFO_VER} を取得..."
  curl -fSL "$MEDIAINFO_URL" -o "$TMP/mediainfo.dmg"
  verify_sha256 "$TMP/mediainfo.dmg" "$MEDIAINFO_SHA256"
  mnt="$(hdiutil attach "$TMP/mediainfo.dmg" -nobrowse -readonly | grep -oE '/Volumes/[^[:space:]]+' | head -1)"
  [ -n "$mnt" ] || { echo "[fetch_vendor] dmg のマウントに失敗" >&2; exit 1; }
  pkg="$(find "$mnt" -name '*.pkg' | head -1)"
  ( cd "$TMP" && xar -xf "$pkg" )
  hdiutil detach "$mnt" >/dev/null || true
  payload="$(find "$TMP" -name Payload | head -1)"
  ( cd "$TMP" && gzcat "$payload" | cpio -i 2>/dev/null )
  src="$(find "$TMP" -type f -path '*bin/mediainfo' | head -1)"
  [ -n "$src" ] || { echo "[fetch_vendor] pkg 内に mediainfo が見つかりません" >&2; exit 1; }
  mkdir -p "$VENDOR/mediainfo"
  cp "$src" "$MEDIAINFO_BIN"
  chmod +x "$MEDIAINFO_BIN"
fi

echo "[fetch_vendor] 完了: $EXIFTOOL_BIN / $FFPROBE_BIN / $MEDIAINFO_BIN"
