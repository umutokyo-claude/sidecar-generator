"""サイドカー JSON ライター."""

from __future__ import annotations

import json
from pathlib import Path

from .schema import Sidecar


def sidecar_path_for(source: Path) -> Path:
    """素材ファイルパスから対応するサイドカー JSON のパスを返す.

    例: A_0001.MXF -> A_0001.MXF.json
    """
    return source.with_suffix(source.suffix + ".json")


def write(sidecar: Sidecar, output_path: Path, overwrite: bool = True) -> Path:
    """Sidecar オブジェクトを JSON ファイルに書き出す."""
    output_path = Path(output_path)
    if output_path.exists() and not overwrite:
        raise FileExistsError(f"{output_path} already exists")
    output_path.write_text(
        json.dumps(sidecar.to_dict(), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return output_path
