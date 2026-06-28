"""MXF パーサ — FUJIFILM GFX ETERNA 55 等の MXF OP-1a ファイルから現像系メタデータを抽出する.

抽出戦略:
  1. MXF ファイルの先頭 4MB をスキャンし、FUJIFILM 独自 Private Local Set (UL 先頭バイト 0E.24) を検出
  2. その Local Set の値領域内に MVTG 署名 (TIFF/EXIF 構造) があり、そこに Make/Model/ISO/F値/シャッター/レンズ/MakerNote が埋まる
  3. MVTG の TIFF 構造はオフセットが特殊なため、+0x08 シフトした synthetic TIFF を作成し ExifTool に解釈させる
  4. ffprobe でコンテナ・映像・音声情報を補完
  5. mediainfo CLI が利用可能ならば RDD18 Acquisition Metadata (シャッター角度・T値・フォーカス距離等) も補完
"""

from __future__ import annotations

import json
import re
import struct
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from . import binaries
from .schema import (
    Audio,
    Camera,
    Container,
    DateTimeInfo,
    DevelopFujifilm,
    Exposure,
    Focus,
    Lens,
    PictureMode,
    Sensor,
    Sidecar,
    Stabilization,
    Timecode,
    Video,
    WhiteBalance,
)

KLV_KEY_PREFIX = b"\x06\x0e\x2b\x34"
FUJIFILM_PRIVATE_OID_BYTE = 0x0E
FUJIFILM_PRIVATE_REG_BYTE = 0x24

HEADER_SCAN_BYTES = 4 * 1024 * 1024  # 4MB
TIFF_SHIFT = 0x08  # synthetic TIFF header size — internal offsets shifted by this


def _read_ber(buf: bytes, off: int) -> tuple[int, int]:
    """BER 長を読み、 (length, bytes_consumed_for_length_field) を返す."""
    b = buf[off]
    if b < 0x80:
        return b, 1
    n = b & 0x7F
    if n == 0 or n > 8:
        return -1, 1
    v = 0
    for i in range(n):
        v = (v << 8) | buf[off + 1 + i]
    return v, 1 + n


def _find_fujifilm_private_set(buf: bytes) -> tuple[int, int] | None:
    """先頭 4MB から FUJIFILM Private Local Set を検出し、値領域の (start, length) を返す."""
    off = 0
    limit = len(buf) - 17
    while off < limit:
        if buf[off : off + 4] != KLV_KEY_PREFIX:
            off += 1
            continue
        ul = buf[off : off + 16]
        # SMPTE Class 14 (private) の組織 ID は UL バイト 8-9 == 0E 24 (= FUJIFILM)
        if ul[8] == FUJIFILM_PRIVATE_OID_BYTE and ul[9] == FUJIFILM_PRIVATE_REG_BYTE:
            length, ld = _read_ber(buf, off + 16)
            if length > 0 and off + 16 + ld + length <= len(buf):
                return off + 16 + ld, length
        # KLV ペイロードをスキップ
        length, ld = _read_ber(buf, off + 16)
        if length <= 0:
            off += 1
            continue
        off += 16 + ld + length
    return None


# ---------- MVTG / TIFF 操作 ----------

_TYPE_LEN = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1, 9: 4, 10: 8, 11: 4, 12: 8}


def _adjust_ifd_offsets(buf: bytearray, ifd_off: int, shift: int) -> None:
    """IFD 内エントリの value/offset を再帰的に shift し、sub-IFD ポインタも辿る."""
    if ifd_off + 2 > len(buf):
        return
    count = struct.unpack_from("<H", buf, ifd_off)[0]
    if count > 4096:
        return
    for i in range(count):
        eoff = ifd_off + 2 + i * 12
        if eoff + 12 > len(buf):
            return
        tag, typ, cnt = struct.unpack_from("<HHI", buf, eoff)
        tlen = _TYPE_LEN.get(typ, 1)
        total = tlen * cnt
        if total > 4:
            old_voff = struct.unpack_from("<I", buf, eoff + 8)[0]
            struct.pack_into("<I", buf, eoff + 8, old_voff + shift)
        if tag in (0x8769, 0x8825):  # ExifIFDPointer / GPSIFDPointer
            sub_off = struct.unpack_from("<I", buf, eoff + 8)[0]
            if total <= 4:
                # インライン値 = sub-IFD オフセット
                struct.pack_into("<I", buf, eoff + 8, sub_off + shift)
                _adjust_ifd_offsets(buf, sub_off, shift)
            else:
                _adjust_ifd_offsets(buf, sub_off, shift)
    next_pos = ifd_off + 2 + count * 12
    if next_pos + 4 <= len(buf):
        next_off = struct.unpack_from("<I", buf, next_pos)[0]
        if next_off != 0:
            struct.pack_into("<I", buf, next_pos, next_off + shift)
            _adjust_ifd_offsets(buf, next_off, shift)


def _build_synthetic_tiff(mvtg_block: bytes) -> bytes:
    """MVTG ブロックからオフセット調整済みの synthetic TIFF を組み立てる."""
    # MVTG ヘッダは 0x14 バイト; TIFF コンテンツは MVTG[0x14:]
    content = bytearray(mvtg_block[0x14:])
    _adjust_ifd_offsets(content, 0, TIFF_SHIFT)
    return b"II*\x00" + struct.pack("<I", TIFF_SHIFT) + bytes(content)


# ---------- ExifTool 呼び出し ----------


def _run_exiftool(tiff_path: Path) -> dict[str, Any]:
    """ExifTool で synthetic TIFF を JSON パースし、tag → 値の dict を返す."""
    exe = binaries.resolve("exiftool")
    if not exe:
        raise RuntimeError(
            "ExifTool が見つかりません。`brew install exiftool` でインストールしてください。"
        )
    # -u / -U フラグを付与すると ExifTool が未デコードの FUJIFILM 独自タグ
    # (FujiFilm:FujiFilm_0xNNNN 形式) も含めて返してくれる。
    # 例: 0x3825 = RecordingFormat (GF/Premista/35mm/Anamorphic/Super35)
    proc = subprocess.run(
        [exe, "-j", "-G1", "-a", "-u", "-U", "-PrintConv", str(tiff_path)],
        capture_output=True,
        check=True,
    )
    text = proc.stdout.decode("utf-8", errors="replace")
    data = json.loads(text)
    if not data:
        return {}
    return data[0]


# ---------- ffprobe 呼び出し ----------


def _run_ffprobe(mxf_path: Path) -> dict[str, Any]:
    """ffprobe で MXF のコンテナ・映像・音声情報を取得."""
    exe = binaries.resolve("ffprobe")
    if not exe:
        raise RuntimeError(
            "ffprobe が見つかりません。`brew install ffmpeg` でインストールしてください。"
        )
    proc = subprocess.run(
        [exe, "-v", "error", "-show_streams", "-show_format", "-print_format", "json", str(mxf_path)],
        capture_output=True,
        check=True,
    )
    text = proc.stdout.decode("utf-8", errors="replace")
    return json.loads(text)


# ---------- mediainfo 呼び出し (オプション、RDD18 補完用) ----------


def _run_mediainfo(mxf_path: Path) -> dict[str, Any] | None:
    """mediainfo CLI が利用可能なら呼び出して RDD18 Acquisition Metadata を取得."""
    exe = binaries.resolve("mediainfo")
    if not exe:
        return None
    try:
        # mediainfo の JSON 出力は稀に非 UTF-8 バイト (機種固有のメタ文字列等) を
        # 含むことがある. errors="replace" で安全にデコードする.
        proc = subprocess.run(
            [exe, "--Output=JSON", str(mxf_path)],
            capture_output=True,
            check=True,
        )
        text = proc.stdout.decode("utf-8", errors="replace")
        return json.loads(text)
    except (subprocess.CalledProcessError, json.JSONDecodeError):
        return None


# ---------- 値変換ユーティリティ ----------


def _to_int(v: Any) -> int | None:
    if v is None:
        return None
    try:
        if isinstance(v, str):
            # 末尾の単位やスペースを除去
            m = re.match(r"\s*([-+]?\d+)", v)
            return int(m.group(1)) if m else None
        return int(v)
    except (TypeError, ValueError):
        return None


def _to_float(v: Any) -> float | None:
    if v is None:
        return None
    try:
        if isinstance(v, str):
            m = re.match(r"\s*([-+]?\d+(?:\.\d+)?)", v)
            return float(m.group(1)) if m else None
        return float(v)
    except (TypeError, ValueError):
        return None


def _str(v: Any) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    return s if s else None


def _normalize_gamma(raw: str | None) -> tuple[str | None, str | None]:
    """VideoRecordingMode の生値から (gamma, gamut) を導出.

    GFX ETERNA 55 仕様: ガンマと色域は連動する.
    """
    if not raw:
        return None, None
    s = raw.strip().lower()
    # ExifTool 既知デコード
    if s == "normal":
        return "Normal", "Rec.709"
    if s == "f-log":
        return "F-Log", "F-Gamut"
    if s == "f-log2":
        return "F-Log2", "F-Gamut"
    if s == "hlg":
        return "HLG", "BT.2100"
    # ExifTool 未登録の生バイナリ値 (Unknown (0xNN) 形式)
    m = re.match(r"unknown\s*\(0x([0-9a-f]+)\)", s)
    if m:
        code = int(m.group(1), 16)
        if code == 0x40:
            # F-Log2 C モード = ガンマ F-Log2 + 色域 F-Gamut C ("C" は色域側)
            return "F-Log2", "F-Gamut C"
    # それ以外は生値をそのまま gamma に流し、gamut は不明
    return raw, None


# FUJIFILM 私的タグ 0x3825 (RecordingFormat) の値 → モード名.
# 実機サンプル (ETERNA の全 5 記録モード) で確定.
# 公式 spec の Format 列 (GF / Premista / 35mm / Anamorphic / Super35) と一致.
_FUJIFILM_RECORDING_FORMAT_TAG = "FujiFilm:FujiFilm_0x3825"
_FUJIFILM_RECORDING_FORMAT_MAP: dict[int, str] = {
    2049: "GF",
    2050: "Premista",
    2051: "35mm",
    2052: "Anamorphic",
    2053: "Super35",
}


def _detect_recording_format(tag_value: Any) -> str | None:
    """FUJIFILM 独自タグ 0x3825 の値からモード名を逆引きする."""
    if tag_value is None:
        return None
    try:
        v = int(tag_value)
    except (TypeError, ValueError):
        return None
    return _FUJIFILM_RECORDING_FORMAT_MAP.get(v)


# B&W / Sepia 系 FilmSimulation は FilmMode タグが消えて FUJIFILM:Saturation
# (0x1003) の値に識別コードが移る FUJIFILM 仕様 (ExifTool FujiFilm モジュール準拠).
# ExifTool は PrintConv 有効時にラベル文字列を返すので、その文字列を canonical 名
# (カメラ UI 上の FilmSimulation 名) に変換する.
_BW_SIMULATION_FROM_SATURATION: dict[str, str] = {
    # ExifTool 実出力に合わせたキー (PrintConv テーブルは公式ドキュメントとラベルが
    # 微妙に違うので、実機サンプルで実測した文字列を採用).
    "acros": "ACROS",
    "acros red filter": "ACROS+R",
    "acros yellow filter": "ACROS+Ye",
    "acros green filter": "ACROS+G",
    "none (b&w)": "Monochrome",
    "b&w red filter": "Monochrome+R",
    "b&w yellow filter": "Monochrome+Ye",
    "b&w green filter": "Monochrome+G",
    "b&w sepia": "Sepia",
}


def _decode_bw_simulation(sat_raw: str | None) -> str | None:
    """Saturation タグの PrintConv ラベルから B&W FilmSimulation 名を逆引きする.

    例: "Acros (standard)" → "ACROS",  "B&W Red Filter" → "Monochrome+R"
    """
    if not sat_raw:
        return None
    s = sat_raw.strip().lower()
    s = re.sub(r"\s*\(standard\)\s*$", "", s)
    return _BW_SIMULATION_FROM_SATURATION.get(s)


def _normalize_container_format(raw: str | None) -> str | None:
    """ffprobe / mediainfo が返すコンテナ表記を短縮形に正規化.

    例: "MXF (Material eXchange Format)" → "MXF"
        "mxf"                              → "MXF"
        "MXF OP-1a"                        → "MXF OP-1a"
    """
    if not raw:
        return None
    s = raw.strip()
    # 末尾の "(...)" 注釈を除去
    s = re.sub(r"\s*\(.*?\)\s*$", "", s)
    # 短縮コード (mxf, mov, mp4, avi 等) を大文字化
    if re.fullmatch(r"[a-z0-9-]+", s):
        s = s.upper()
    return s if s else None


def _convert_nd_filter(raw: Any) -> str | None:
    """RDD18 NeutralDensityFilterWheelSetting を ND 密度値 (X.XXX) に変換.

    GFX ETERNA 55 の MXF メタデータ仕様:
    - LocalTag 0x8103 に UINT16 で「段数」整数だけが書かれる (denominator のみ)
    - mediainfo は SMPTE 仕様 (Rational) に合わせて "1/N" 表記で出力
    - カメラ UI は 0.015 刻みで連続可変表示するが、メタデータには最寄りの
      0.3 刻みに丸めた段数のみ記録される (1=ND0.3 / 2=ND0.6 / 3=ND0.9 / ...)

    実機検証 (ND 0.6→0.9 を 21 段で振った実機サンプル):
      UI 表示 ~0.75 未満のクリップ群 → value=2 → "0.600"
      UI 表示 ~0.75 以上のクリップ群 → value=3 → "0.900"

    入力:
      "1/2"  → "0.600"
      "1/3"  → "0.900"
      "1/N"  → str(round(N * 0.3, 3))  ("0.300" / "1.200" 等)
      "0"    → None (ND 未使用)
      None / 解釈不能 → None
    """
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    # 想定形式 "1/N" の N を抽出
    m = re.fullmatch(r"\s*1\s*/\s*(\d+)\s*", s)
    if m:
        try:
            n = int(m.group(1))
        except ValueError:
            return s
        if n == 0:
            return None
        return f"{n * 0.3:.1f}"
    # 整数値だけ (例: "0" "1" "2") が来た場合のフォールバック
    if s.isdigit():
        n = int(s)
        if n == 0:
            return None
        return f"{n * 0.3:.1f}"
    # 想定外フォーマット: 元値をそのまま返して情報損失を避ける
    return s


# ---------- マッピング ----------


def _map_exif_and_makernote(exif: dict[str, Any], sidecar: Sidecar) -> None:
    """ExifTool が返した dict を Sidecar の対応フィールドへ詰める."""
    # IFD0 / Camera
    sidecar.camera.make = _str(exif.get("IFD0:Make")) or _str(exif.get("EXIF:Make"))
    sidecar.camera.model = _str(exif.get("IFD0:Model")) or _str(exif.get("EXIF:Model"))

    # ExifIFD / Exposure
    sidecar.exposure.iso = _to_int(exif.get("ExifIFD:ISO"))
    sidecar.exposure.sensitivity_type = _str(exif.get("ExifIFD:SensitivityType"))
    sidecar.exposure.f_number = _to_float(exif.get("ExifIFD:FNumber"))
    sidecar.exposure.shutter_time_sec = _str(exif.get("ExifIFD:ExposureTime"))
    sidecar.exposure.exposure_compensation = _to_float(
        exif.get("ExifIFD:ExposureCompensation")
    )
    sidecar.exposure.metering_mode = _str(exif.get("ExifIFD:MeteringMode"))

    # Datetime
    sidecar.datetime.datetime_original = _str(exif.get("ExifIFD:DateTimeOriginal"))
    sidecar.datetime.offset_time = _str(exif.get("ExifIFD:OffsetTimeOriginal")) or _str(
        exif.get("ExifIFD:OffsetTime")
    )
    sidecar.datetime.subsec_time = _str(exif.get("ExifIFD:SubSecTimeOriginal"))

    # Lens
    sidecar.lens.make = _str(exif.get("ExifIFD:LensMake"))
    sidecar.lens.model = _str(exif.get("ExifIFD:LensModel"))
    sidecar.lens.info_range = _str(exif.get("Composite:LensID")) or _str(
        exif.get("ExifIFD:LensInfo")
    )

    # FujiFilm MakerNote
    sidecar.camera.internal_serial = _str(exif.get("FujiFilm:InternalSerialNumber"))
    sidecar.develop_fujifilm.film_mode = _str(exif.get("FujiFilm:FilmMode"))
    sidecar.develop_fujifilm.highlight_tone = _to_int(exif.get("FujiFilm:HighlightTone"))
    sidecar.develop_fujifilm.shadow_tone = _to_int(exif.get("FujiFilm:ShadowTone"))
    sidecar.develop_fujifilm.sharpness = _to_int(exif.get("FujiFilm:Sharpness"))
    # Saturation タグは通常 -4〜+4 の数値だが、B&W FilmSimulation 選択時は
    # 識別コード文字列 ("Acros (standard)" 等) に置き換わる. その場合は数値変換せず None.
    _sat_raw = _str(exif.get("FujiFilm:Saturation"))
    sidecar.develop_fujifilm.saturation = (
        _to_int(_sat_raw) if _to_int(_sat_raw) is not None else None
    )
    sidecar.develop_fujifilm.noise_reduction = _to_int(exif.get("FujiFilm:NoiseReduction"))
    sidecar.develop_fujifilm.grain_effect_roughness = _str(
        exif.get("FujiFilm:GrainEffectRoughness")
    )
    sidecar.develop_fujifilm.quality = _str(exif.get("FujiFilm:Quality"))

    sidecar.white_balance.mode = _str(exif.get("FujiFilm:WhiteBalance"))
    sidecar.white_balance.color_temperature_k = _to_int(
        exif.get("FujiFilm:ColorTemperature")
    )

    sidecar.picture_mode.picture_mode = _str(exif.get("FujiFilm:PictureMode"))
    sidecar.picture_mode.focus_mode = _str(exif.get("FujiFilm:FocusMode"))
    sidecar.picture_mode.auto_bracketing = _str(exif.get("FujiFilm:AutoBracketing"))
    sidecar.picture_mode.video_recording_mode_raw = _str(
        exif.get("FujiFilm:VideoRecordingMode")
    )
    sidecar.picture_mode.video_compression_raw = _str(
        exif.get("FujiFilm:VideoCompression")
    )

    # FUJIFILM 独自タグ 0x3825 からセンサークロップモード名を取得.
    # GFX ETERNA 55 のメニュー上の "Format" 選択値 (GF / Premista / 35mm /
    # Anamorphic / Super35) と一致する.
    sidecar.picture_mode.recording_format = _detect_recording_format(
        exif.get(_FUJIFILM_RECORDING_FORMAT_TAG)
    )

    # VideoRecordingMode を実態の Gamma / Gamut に正規化.
    # GFX ETERNA 55 のガンマ／色域はカメラ仕様上、下記の組み合わせに連動する:
    #   Film Simulation + Rec.709
    #   F-Log    + F-Gamut
    #   F-Log2   + F-Gamut
    #   F-Log2   + F-Gamut C  (F-Log2 C モード / 本機専用。"C" は色域側)
    #   HLG      + BT.2100
    # ExifTool の VideoRecordingMode は "F-log" / "F-log2" / "Normal" を
    # デコード済みで返すが、0x40 (= F-Log2 C モード) は未登録なので "Unknown (0x40)"
    # として返る。ここで人間可読な統一表記に揃える.
    gamma, gamut = _normalize_gamma(sidecar.picture_mode.video_recording_mode_raw)
    sidecar.picture_mode.gamma = gamma
    sidecar.picture_mode.gamut = gamut

    # log 撮影時の FilmMode はカメラが書き込むダミー値 (GFX ETERNA 55 では "Eterna" 固定、
    # GFX100 II では "Provia" 固定) で実態を反映しないため、log 検出時は None 化する.
    if gamma and gamma.startswith("F-Log"):
        sidecar.develop_fujifilm.film_mode = None

    # B&W / Sepia FilmSimulation は FilmMode タグが空で Saturation タグに識別コードが入る.
    # film_mode が未確定なら Saturation 文字列から逆引きして埋める.
    if sidecar.develop_fujifilm.film_mode is None:
        bw_sim = _decode_bw_simulation(_sat_raw)
        if bw_sim is not None:
            sidecar.develop_fujifilm.film_mode = bw_sim

    sidecar.focus.focus_warning = _str(exif.get("FujiFilm:FocusWarning"))
    sidecar.focus.blur_warning = _str(exif.get("FujiFilm:BlurWarning"))
    sidecar.exposure.exposure_warning = _str(exif.get("FujiFilm:ExposureWarning"))

    sidecar.lens.min_focal_length_mm = _to_float(exif.get("FujiFilm:MinFocalLength"))
    sidecar.lens.max_focal_length_mm = _to_float(exif.get("FujiFilm:MaxFocalLength"))
    sidecar.lens.max_aperture_at_min = _to_float(
        exif.get("FujiFilm:MaxApertureAtMinFocal")
    )
    sidecar.lens.max_aperture_at_max = _to_float(
        exif.get("FujiFilm:MaxApertureAtMaxFocal")
    )
    sidecar.lens.peripheral_lighting_correction = _str(
        exif.get("FujiFilm:PeripheralLighting")
    )

    sidecar.stabilization.image_stabilization = _str(
        exif.get("FujiFilm:ImageStabilization")
    )


def _map_ffprobe(probe: dict[str, Any], sidecar: Sidecar) -> None:
    """ffprobe の結果を Container/Video/Audio/Timecode に詰める."""
    fmt = probe.get("format", {})
    # format_long_name は "MXF (Material eXchange Format)" 等の冗長表記なので
    # 正規化してから格納する.
    sidecar.container.format = _normalize_container_format(
        _str(fmt.get("format_long_name")) or _str(fmt.get("format_name"))
    )
    sidecar.container.duration_sec = _to_float(fmt.get("duration"))
    bitrate_bps = _to_float(fmt.get("bit_rate"))
    if bitrate_bps:
        sidecar.container.bitrate_mbps = round(bitrate_bps / 1_000_000, 1)

    for stream in probe.get("streams", []):
        ctype = stream.get("codec_type")
        if ctype == "video":
            sidecar.video.codec = _str(stream.get("codec_long_name")) or _str(
                stream.get("codec_name")
            )
            sidecar.video.width = _to_int(stream.get("width"))
            sidecar.video.height = _to_int(stream.get("height"))
            sidecar.video.bit_depth = _to_int(stream.get("bits_per_raw_sample"))
            sidecar.video.chroma = _str(stream.get("pix_fmt"))
            sidecar.video.color_range = (
                "Limited" if stream.get("color_range") == "tv" else _str(stream.get("color_range"))
            )
            sidecar.video.color_primaries = _str(stream.get("color_primaries"))
            sidecar.video.matrix_coefficients = _str(stream.get("color_space"))
            # framerate
            r = stream.get("r_frame_rate")
            if r and "/" in r:
                num, den = r.split("/")
                if int(den) != 0:
                    fr = int(num) / int(den)
                    sidecar.container.framerate = f"{fr:.3f}"
                    # capture_framerate は RDD18 の CaptureFrameRate(撮影レート) を正とする。
                    # ここではコンテナ/プロジェクト fps を暫定フォールバックとして入れ、
                    # mediainfo で CaptureFrameRate が取れれば _map_mediainfo で上書きする。
                    if sidecar.sensor.capture_framerate is None:
                        sidecar.sensor.capture_framerate = sidecar.container.framerate
            sidecar.sensor.readout_mode = (
                "Progressive frame" if stream.get("field_order") == "progressive" else _str(
                    stream.get("field_order")
                )
            )
        elif ctype == "audio":
            sidecar.audio.codec = _str(stream.get("codec_long_name")) or _str(
                stream.get("codec_name")
            )
            sidecar.audio.sample_rate = _to_int(stream.get("sample_rate"))
            sidecar.audio.channels = _to_int(stream.get("channels"))


def _map_mediainfo(mi: dict[str, Any], sidecar: Sidecar) -> None:
    """MediaInfo の結果から RDD18 Acquisition Metadata を補完."""
    media = mi.get("media", {})
    tracks = media.get("track", [])
    for tr in tracks:
        ttype = tr.get("@type")
        if ttype == "General":
            enc_app = tr.get("Encoded_Application_Name")
            ver = tr.get("Encoded_Application_Version")
            if enc_app:
                sidecar.camera.firmware = _str(ver) or sidecar.camera.firmware
            if not sidecar.container.format:
                fmt_str = _normalize_container_format(_str(tr.get("Format")))
                fp = _str(tr.get("Format_Profile"))
                if fmt_str and fp:
                    sidecar.container.format = f"{fmt_str} {fp}"
                else:
                    sidecar.container.format = fmt_str
        elif ttype == "Video":
            tc = tr.get("transfer_characteristics")
            if tc and re.fullmatch(r"[0-9A-Fa-f]{16}", tc):
                sidecar.video.transfer_characteristic_ul = tc.upper()
                # 実態の Gamma が既に取れていればヒントに採用、
                # なければ FUJIFILM の Private UL 帯であることだけ示す
                if sidecar.picture_mode.gamma:
                    sidecar.video.transfer_characteristic_hint = sidecar.picture_mode.gamma
                else:
                    sidecar.video.transfer_characteristic_hint = "FUJIFILM Private"
            cp = _str(tr.get("colour_primaries"))
            if cp:
                sidecar.video.color_primaries = cp
            mc = _str(tr.get("matrix_coefficients"))
            if mc:
                sidecar.video.matrix_coefficients = mc
        elif ttype == "Other":
            fmt = tr.get("Format")
            if fmt == "Acquisition Metadata":
                extra = tr.get("extra", {})
                sidecar.exposure.t_number = _to_float(
                    extra.get("IrisTNumber_FirstFrame")
                )
                # ffprobe の F値より MediaInfo の RDD18 値を優先（より正確）
                f_num = _to_float(extra.get("IrisFNumber_FirstFrame"))
                if f_num is not None and sidecar.exposure.f_number is None:
                    sidecar.exposure.f_number = f_num
                sidecar.exposure.shutter_angle_deg = _to_float(
                    extra.get("ShutterSpeed_Angle_FirstFrame")
                )
                # FocusPosition (m)
                sidecar.focus.focus_position_m = _to_float(
                    extra.get("FocusPositionFromImagePlane_FirstFrame")
                )
                # 実焦点距離 (RDD18 値は 1/100 mm 単位、1/100 で割る)
                raw_focal = _to_float(extra.get("LensZoomActualFocalLength_FirstFrame"))
                if raw_focal is not None:
                    sidecar.lens.actual_focal_length_mm = round(raw_focal / 100, 2)
                sidecar.exposure.nd_filter = _convert_nd_filter(
                    extra.get("NeutralDensityFilterWheelSetting_FirstFrame")
                )
                # Camera FPS = センサー撮影フレームレート (RDD18 CaptureFrameRate)。
                # プロジェクト/タイムライン fps (container.framerate) とは別物で、
                # S&F/オフスピード時に分離する。取れれば capture_framerate を上書き。
                cfr = _to_float(extra.get("CaptureFrameRate_FirstFrame"))
                if cfr is not None:
                    sidecar.sensor.capture_framerate = f"{cfr:.3f}"
                # AE モード
                sidecar.exposure.mode = _str(extra.get("AutoExposureMode_FirstFrame"))
                sidecar.focus.af_area_setting = _str(
                    extra.get("AutoFocusSensingAreaSetting_FirstFrame")
                )
                sidecar.white_balance.auto_mode = _str(
                    extra.get("AutoWhiteBalanceMode_FirstFrame")
                )
                # WB Kelvin (RDD18 が一致するはずなので確認用)
                wb_k = _to_int(extra.get("WhiteBalance_FirstFrame"))
                if wb_k is not None and sidecar.white_balance.color_temperature_k is None:
                    sidecar.white_balance.color_temperature_k = wb_k
                # Electrical Extender
                sidecar.lens.electrical_extender_pct = _to_int(
                    extra.get("ElectricalExtenderMagnification_FirstFrame")
                )
                # レンズ名 (MakerNote と一致するはず、補完用)
                if not sidecar.lens.model:
                    sidecar.lens.model = _str(extra.get("LensAttributes_FirstFrame"))
        elif ttype == "Other" and tr.get("Type") == "Time code":
            settings = tr.get("TimeCode_Settings", "")
            if "Material" in settings:
                sidecar.timecode.first = _str(tr.get("TimeCode_FirstFrame"))
                sidecar.timecode.last = _str(tr.get("TimeCode_LastFrame"))


# ---------- 公開 API ----------


def parse(mxf_path: Path) -> Sidecar:
    """MXF ファイルからメタデータを抽出し Sidecar オブジェクトを返す."""
    mxf_path = Path(mxf_path)
    if not mxf_path.is_file():
        raise FileNotFoundError(f"MXF file not found: {mxf_path}")

    sidecar = Sidecar(source_file=mxf_path.name)

    # 1. MXF ヘッダから FUJIFILM Private Set を探し、MVTG → synthetic TIFF → ExifTool
    with open(mxf_path, "rb") as f:
        head = f.read(HEADER_SCAN_BYTES)

    result = _find_fujifilm_private_set(head)
    if result is not None:
        value_off, value_len = result
        value = head[value_off : value_off + value_len]
        mvtg_idx = value.find(b"MVTG")
        if mvtg_idx >= 0:
            mvtg_block = value[mvtg_idx:]
            tiff = _build_synthetic_tiff(mvtg_block)
            with tempfile.NamedTemporaryFile(suffix=".tif", delete=False) as tf:
                tf.write(tiff)
                tiff_path = Path(tf.name)
            try:
                exif = _run_exiftool(tiff_path)
                _map_exif_and_makernote(exif, sidecar)
            finally:
                try:
                    tiff_path.unlink()
                except FileNotFoundError:
                    pass

    # 2. ffprobe でコンテナ・映像・音声
    probe = _run_ffprobe(mxf_path)
    _map_ffprobe(probe, sidecar)

    # 3. mediainfo で RDD18 補完 (オプション)
    mi = _run_mediainfo(mxf_path)
    if mi is not None:
        _map_mediainfo(mi, sidecar)

    return sidecar
