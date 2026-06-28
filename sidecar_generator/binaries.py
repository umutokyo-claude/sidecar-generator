"""外部 CLI ツールの実行パス解決ヘルパー.

.app バンドル実行時 (PyInstaller frozen) は Contents/Resources/bin/ 配下に
同梱したバイナリを優先して返す. 開発時 (python gui.py 直起動) は従来通り
shutil.which() で PATH 検索する.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path


# .app 内のバイナリ配置構成 (Contents/Resources/bin/ からの相対パス).
_BUNDLED_LAYOUT: dict[str, str] = {
    "exiftool": "exiftool/exiftool",
    "ffprobe": "ffprobe",
    "mediainfo": "mediainfo/mediainfo",
}


def _bundle_bin_root() -> Path | None:
    """PyInstaller frozen 時のみ Resources/bin/ のフルパスを返す."""
    if not getattr(sys, "frozen", False):
        return None
    # PyInstaller --onedir で .app 化した場合、sys.executable は
    # <App>.app/Contents/MacOS/<exe> を指す. Resources/ はその隣.
    exe_dir = Path(sys.executable).resolve().parent
    candidates = [
        exe_dir.parent / "Resources" / "bin",  # .app/Contents/Resources/bin
        Path(getattr(sys, "_MEIPASS", "")) / "bin" if getattr(sys, "_MEIPASS", None) else None,
    ]
    for c in candidates:
        if c and c.is_dir():
            return c
    return None


def resolve(name: str) -> str | None:
    """外部 CLI の実行パスを返す. 見つからなければ None.

    .app 同梱 → PATH の順で探索する.
    """
    root = _bundle_bin_root()
    if root is not None:
        rel = _BUNDLED_LAYOUT.get(name, name)
        candidate = root / rel
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return shutil.which(name)


def subprocess_env() -> dict[str, str]:
    """subprocess.run に渡す環境変数辞書を返す.

    .app を Finder/Launchpad から起動すると LANG / LC_ALL が未設定で C ロケール
    扱いになり、mediainfo 等が日本語パスを ASCII に潰してしまう (UnicodeDecodeError).
    UTF-8 ロケールを明示的に設定して subprocess に渡す.
    """
    env = os.environ.copy()
    env.setdefault("LANG", "en_US.UTF-8")
    env.setdefault("LC_ALL", "en_US.UTF-8")
    return env
