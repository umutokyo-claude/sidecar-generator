"""ファイル拡張子で MXF / MOV パーサに振り分ける."""

from __future__ import annotations

from pathlib import Path

from . import jpg_parser, mov_parser, mxf_parser
from .schema import Sidecar

SUPPORTED_EXTENSIONS = (".mxf", ".mov", ".jpg", ".jpeg")


def is_supported(path: Path) -> bool:
    return path.suffix.lower() in SUPPORTED_EXTENSIONS


def extract(path: Path) -> Sidecar:
    """ファイルからメタデータを抽出し Sidecar を返す."""
    path = Path(path)
    ext = path.suffix.lower()
    if ext == ".mxf":
        return mxf_parser.parse(path)
    if ext == ".mov":
        return mov_parser.parse(path)
    if ext in (".jpg", ".jpeg"):
        return jpg_parser.parse(path)
    raise ValueError(f"Unsupported file extension: {ext} ({path})")
