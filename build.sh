#!/bin/bash
# Sidecar Generator .app ビルドスクリプト.
# Python.framework 3.10 + PyInstaller で自己完結型 .app を生成、ad-hoc 署名する.
#
# 出力先はリポジトリ外のローカル作業ディレクトリ (既定 ~/Build/Sidecar Generator/).

set -euo pipefail

cd "$(dirname "$0")"

PYTHON_BIN="${PYTHON_BIN:-/Library/Frameworks/Python.framework/Versions/3.10/bin/python3}"

# リポジトリ外のローカル作業ディレクトリ (SIDECAR_BUILD_OUT 環境変数で上書き可).
OUT_ROOT="${SIDECAR_BUILD_OUT:-$HOME/Build/Sidecar Generator}"
BUILD_DIR="$OUT_ROOT/build"
DIST_DIR="$OUT_ROOT/dist"
APP_PATH="$DIST_DIR/Sidecar Generator.app"

# ビルド用 venv も OUT_ROOT 配下 (リポジトリ外) に置く. クラウド同期フォルダ配下だと
# pip / PyInstaller が大量の小ファイルを書くたびに同期が走り極端に遅くなるため.
BUILD_VENV="$OUT_ROOT/.build-venv"
mkdir -p "$OUT_ROOT"

if [ ! -x "$PYTHON_BIN" ]; then
  echo "[build] Python.framework 3.10 が見つかりません: $PYTHON_BIN" >&2
  echo "[build] PYTHON_BIN 環境変数で別の python3 を指定するか、" >&2
  echo "[build] python.org から Python 3.10 をインストールしてください." >&2
  exit 1
fi

# 必須コマンドの存在確認.
for cmd in codesign; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "[build] $cmd が見つかりません (Xcode Command Line Tools をインストールしてください)" >&2
    exit 1
  fi
done

# vendor バイナリを配布元から取得 (未取得時のみ). 再配布制約のため
# バイナリ実体はリポジトリにコミットせず、ビルド時にここで staging する.
echo "[build] (0/5) vendor バイナリを確認・取得 (scripts/fetch_vendor.sh)..."
./scripts/fetch_vendor.sh

# 取得後の存在確認.
for f in vendor/exiftool/exiftool vendor/ffprobe vendor/mediainfo/mediainfo; do
  if [ ! -f "$f" ]; then
    echo "[build] vendor バイナリが不足: $f" >&2
    echo "[build] scripts/fetch_vendor.sh / vendor/README.md の取得手順を参照してください." >&2
    exit 1
  fi
done

mkdir -p "$OUT_ROOT"

echo "[build] (1/5) ビルド用 venv を準備..."
if [ ! -d "$BUILD_VENV" ]; then
  "$PYTHON_BIN" -m venv "$BUILD_VENV"
fi
"$BUILD_VENV/bin/pip" install --upgrade pip --quiet
"$BUILD_VENV/bin/pip" install --quiet -r requirements.txt pyinstaller

echo "[build] (2/5) PyInstaller 実行 -> $OUT_ROOT (リポジトリ外)..."
"$BUILD_VENV/bin/pyinstaller" sidecar_generator.spec --noconfirm --clean \
  --workpath "$BUILD_DIR" --distpath "$DIST_DIR"

echo "[build] (3/5) ビルド成果物を検証..."
if [ ! -d "$APP_PATH" ]; then
  echo "[build] .app の生成に失敗: $APP_PATH" >&2
  exit 1
fi

echo "[build] (3.5/5) 未使用 PySide6 Qt フレームワーク/QML/翻訳を prune..."
# PyInstaller の PySide6 標準フックは QtWebEngineCore (単独 216MB) 等 Qt 全フレームワークを
# 同梱する. Python モジュールの spec excludes では Qt フレームワーク本体は落ちないため、
# ビルド後に「実際に使うモジュールの otool 依存閉包」だけ残して他を削除する.
# gui.py が import するのは QtCore/QtGui/QtWidgets のみ. アイコン/印刷の保険で QtSvg/
# QtPrintSupport/QtDBus も種に含め、それらが依存するフレームワークは閉包計算で自動的に残す.
QT_DIR="$APP_PATH/Contents/Resources/PySide6/Qt"
QT_LIB="$QT_DIR/lib"
if [ -d "$QT_LIB" ]; then
  keep=" "
  queue="QtCore QtGui QtWidgets QtSvg QtPrintSupport QtDBus"
  while [ -n "$queue" ]; do
    next=""
    for fw in $queue; do
      case "$keep" in *" $fw "*) continue ;; esac
      keep="$keep$fw "
      bin="$QT_LIB/$fw.framework/Versions/A/$fw"
      [ -f "$bin" ] || bin="$QT_LIB/$fw.framework/$fw"
      [ -f "$bin" ] || continue
      for d in $(otool -L "$bin" 2>/dev/null | grep -oE '/Qt[A-Za-z0-9]+\.framework' | sed -E 's#/##; s#\.framework##' | sort -u); do
        case "$keep" in *" $d "*) ;; *) next="$next $d" ;; esac
      done
    done
    queue="$next"
  done
  echo "[build]   keep:$keep"
  removed=0
  for path in "$QT_LIB"/*.framework; do
    fw=$(basename "$path" .framework)
    case "$keep" in
      *" $fw "*) ;;
      *) rm -rf "$path"; removed=$((removed + 1)) ;;
    esac
  done
  echo "[build]   removed $removed frameworks"
  # QML/翻訳/WebEngine リソースは QtQml/QtWebEngine 不使用のため丸ごと不要.
  rm -rf "$QT_DIR/qml" "$QT_DIR/translations" "$QT_DIR/resources" 2>/dev/null || true
  # PySide6 同梱の Qt 開発ツール (Assistant/Designer/Linguist) は未使用. かつ内部の
  # MacOS 実行ファイルが symlink で codesign --deep --strict を弾くため除去する.
  rm -rf "$APP_PATH/Contents/Frameworks/PySide6/"*.app \
         "$APP_PATH/Contents/Frameworks/PySide6/"*__dot__app 2>/dev/null || true
  # 削除済みフレームワーク等を指す壊れたシンボリックリンクを除去する. 残すと codesign の
  # 封印 (Sealed Resources) に欠損ターゲットが入り、--verify 失敗 = Finder 起動時に
  # Gatekeeper が「壊れている」と弾く. 署名は次の (5/5) で清浄なバンドルに対し行う.
  find "$APP_PATH" -type l ! -exec test -e {} \; -delete 2>/dev/null || true
fi

echo "[build] (4/5) 同梱バイナリの実行権限を再設定..."
chmod +x "$APP_PATH/Contents/Resources/bin/exiftool/exiftool"
chmod +x "$APP_PATH/Contents/Resources/bin/ffprobe"
chmod +x "$APP_PATH/Contents/Resources/bin/mediainfo/mediainfo"

echo "[build] (5/5) ad-hoc 署名..."
codesign --force --deep --sign - "$APP_PATH"

echo ""
echo "[build] 完了: $APP_PATH"
echo "[build] 起動確認: open \"$APP_PATH\""
echo "[build] /Applications/ に手動コピーすると Finder からダブルクリック起動できます."
