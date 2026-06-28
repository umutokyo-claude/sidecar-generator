"""JPEG パーサ — GFX ETERNA 55 等が記録する静止画 JPEG 用.

GFX ETERNA 55 の JPEG はカメラ内部記録の MOV と同一の FujiFilm MakerNote +
ExifIFD + IFD0 を保持するため、MakerNote / Exif の抽出は MOV パーサの
`_map_fujifilm_mov` をそのまま再利用する. 静止画固有の差分 (コンテナが
QuickTime ではなく JPEG、映像が動画ストリームではなく 1 枚画像) だけを
あとから上書きする. ffprobe は呼ばない (静止画).
"""

from __future__ import annotations

from pathlib import Path

from .schema import Sidecar
from .mov_parser import _map_fujifilm_mov, _run_exiftool, _str, _to_int


def parse(jpg_path: Path) -> Sidecar:
    """JPEG ファイルからメタデータを抽出し Sidecar を返す."""
    jpg_path = Path(jpg_path)
    if not jpg_path.is_file():
        raise FileNotFoundError(f"JPEG file not found: {jpg_path}")

    sidecar = Sidecar(source_file=jpg_path.name)
    exif = _run_exiftool(jpg_path)

    # MakerNote / Exif メタは MOV と同一構造のため共通ロジックで一括充填.
    # (camera / exposure / develop_fujifilm / white_balance / picture_mode /
    #  lens / focus / stabilization / datetime / recording_format[0x3825] /
    #  gamma・gamut[VideoRecordingMode フォールバック])
    _map_fujifilm_mov(exif, sidecar)

    # 静止画固有の上書き. MOV 経路は QuickTime/Track1 グループを見るが JPEG には
    # 無く None になるため、JPEG では File グループから埋め直す.
    sidecar.container.format = "JPEG"
    # duration_sec / framerate / bitrate_mbps は静止画なので None のまま.

    sidecar.video.codec = "JPEG"
    sidecar.video.width = _to_int(exif.get("File:ImageWidth"))
    sidecar.video.height = _to_int(exif.get("File:ImageHeight"))
    sidecar.video.bit_depth = _to_int(exif.get("File:BitsPerSample"))
    sidecar.video.chroma = _str(exif.get("File:YCbCrSubSampling"))

    return sidecar
