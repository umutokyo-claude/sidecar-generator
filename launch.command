#!/bin/bash
# Sidecar Generator — ダブルクリック起動ランチャー
# 初回起動時のみ venv を作成し依存関係をインストールし、以降は即起動する.

set -e

cd "$(dirname "$0")"

# .app から起動された場合は macOS が PATH に Homebrew を含めないので明示追加.
# (ターミナル経由なら .zshrc が読み込まれて自然に通るが、Finder/Dock 経由は素の PATH)
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"

VENV_DIR=".venv"
PYTHON_BIN="${PYTHON_BIN:-python3}"

if [ ! -d "$VENV_DIR" ]; then
  echo "[Sidecar Generator] 初回セットアップ: venv を作成し依存関係をインストールします..."
  "$PYTHON_BIN" -m venv "$VENV_DIR"
  "$VENV_DIR/bin/pip" install --upgrade pip
  "$VENV_DIR/bin/pip" install -r requirements.txt
  echo "[Sidecar Generator] セットアップ完了."
fi

# 依存ツールの存在確認 (exiftool / ffprobe は必須、mediainfo はオプション)
MISSING=""
command -v exiftool >/dev/null 2>&1 || MISSING="$MISSING exiftool"
command -v ffprobe  >/dev/null 2>&1 || MISSING="$MISSING ffprobe"

if [ -n "$MISSING" ]; then
  osascript -e "display alert \"必須ツールが見つかりません\" message \"以下を Homebrew でインストールしてください:$MISSING\n\nbrew install$MISSING\n(ffprobe は brew install ffmpeg)\" as critical"
  exit 1
fi

if ! command -v mediainfo >/dev/null 2>&1; then
  echo "[Sidecar Generator] note: mediainfo CLI が未インストールです。一部のメタデータ (シャッター角度・T値・フォーカス距離等) が抽出されません。brew install media-info で有効化できます."
fi

exec "$VENV_DIR/bin/python" gui.py
