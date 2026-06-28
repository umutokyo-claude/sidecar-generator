"""MOV パーサ — GFX100 II 等の QuickTime ProRes ファイル用.

GFX ETERNA 55 と違い、QuickTime コンテナ内の FUJIFILM MakerNote は ExifTool がネイティブで解釈できるため特殊処理は不要.
ガンマ・色域は Apple ProApps Customcolor キー（FUJIFILM が撮影時に書き込む）を一次情報源にする.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

from . import binaries
from .schema import Sidecar
from .mxf_parser import _decode_bw_simulation, _run_ffprobe


def _run_exiftool(path: Path) -> dict[str, Any]:
    exe = binaries.resolve("exiftool")
    if not exe:
        raise RuntimeError(
            "ExifTool が見つかりません。`brew install exiftool` でインストールしてください。"
        )
    # -u -U: 未デコードの FUJIFILM 私的タグ (0x3825 等) も取得する.
    proc = subprocess.run(
        [exe, "-j", "-G1", "-a", "-u", "-U", "-PrintConv", str(path)],
        capture_output=True,
        check=True,
    )
    text = proc.stdout.decode("utf-8", errors="replace")
    data = json.loads(text)
    return data[0] if data else {}


def _str(v: Any) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    return s if s else None


def _to_int(v: Any) -> int | None:
    if v is None:
        return None
    try:
        if isinstance(v, str):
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


# Apple ProApps Customcolor (FUJIFILM が QuickTime Keys atom に書き込む色空間識別子) を
# 実態のガンマ／色域に正規化する.
# 色域名は MXF パーサ側 (GFX ETERNA 55) の表記と統一して "F-Gamut C" を使う
# (Apple 側は "f-cinegamut" だが、出力は短縮形に揃える).
_APPLE_PROAPPS_COLOR_MAP: dict[str, tuple[str, str]] = {
    "com.fujifilm.bt709": ("Normal", "Rec.709"),
    "com.fujifilm.f-gamut.f-log": ("F-Log", "F-Gamut"),
    "com.fujifilm.f-gamut.f-log2": ("F-Log2", "F-Gamut"),
    "com.fujifilm.f-cinegamut.f-log2": ("F-Log2", "F-Gamut C"),
    "com.fujifilm.hlg": ("HLG", "BT.2100"),
    "com.fujifilm.bt2100": ("HLG", "BT.2100"),
}


def _normalize_gamma_from_apple_proapps(raw: str | None) -> tuple[str | None, str | None]:
    """Apple ProApps Customcolor 文字列から (gamma, gamut) を導出."""
    if not raw:
        return None, None
    return _APPLE_PROAPPS_COLOR_MAP.get(raw.strip().lower(), (None, None))


def _normalize_gamma_from_video_recording_mode(
    raw: str | None,
) -> tuple[str | None, str | None]:
    """VideoRecordingMode (FUJIFILM 0x3804) からのフォールバック導出.

    MXF パーサ側 (_normalize_gamma) と同じロジックの簡易版.
    """
    if not raw:
        return None, None
    s = raw.strip().lower()
    if s == "normal":
        return "Normal", "Rec.709"
    if s == "f-log":
        return "F-Log", "F-Gamut"
    if s == "f-log2":
        return "F-Log2", "F-Gamut"
    if s == "hlg":
        return "HLG", "BT.2100"
    m = re.match(r"unknown\s*\(0x([0-9a-f]+)\)", s)
    if m and int(m.group(1), 16) == 0x40:
        return "F-Log2", "F-Gamut C"
    return None, None


def _map_fujifilm_mov(exif: dict[str, Any], sidecar: Sidecar) -> None:
    """FujiFilm MakerNote を持つ通常 MOV / プロキシからメタデータを抽出する.

    GFX100 II / GFX ETERNA 55 のカメラ内部記録、およびカメラ生成プロキシ
    (H.264 / ProRes 422 Proxy) が該当. これらは MakerNote を保持するため、
    内部 MXF/MOV と同等の現像系メタデータ (FilmSimulation / トーン /
    シャープネス / レンズ等) が取得できる.
    """
    # コンテナ / 映像 / 音声 (QuickTime グループから)
    sidecar.container.format = _str(exif.get("File:FileType")) or "QuickTime"
    sidecar.container.duration_sec = _to_float(exif.get("QuickTime:Duration"))
    sidecar.container.framerate = _str(exif.get("Track1:VideoFrameRate")) or _str(
        exif.get("QuickTime:VideoFrameRate")
    )
    bitrate = _to_float(exif.get("QuickTime:AvgBitrate"))
    if bitrate is not None:
        sidecar.container.bitrate_mbps = round(bitrate / 1_000_000, 1)

    sidecar.video.codec = _str(exif.get("Track1:CompressorName")) or _str(
        exif.get("Track1:VideoCodec")
    )
    sidecar.video.width = _to_int(exif.get("Track1:ImageWidth")) or _to_int(
        exif.get("QuickTime:ImageWidth")
    )
    sidecar.video.height = _to_int(exif.get("Track1:ImageHeight")) or _to_int(
        exif.get("QuickTime:ImageHeight")
    )
    sidecar.video.bit_depth = _to_int(exif.get("Track1:BitDepth"))
    sidecar.video.color_primaries = _str(exif.get("Track1:ColorPrimaries"))
    sidecar.video.matrix_coefficients = _str(exif.get("Track1:MatrixCoefficients"))

    # Camera (GFX100 II MOV は IFD0 グループに Make/Model がある. EXIF: は -G1 環境では出ない)
    sidecar.camera.make = (
        _str(exif.get("IFD0:Make"))
        or _str(exif.get("Keys:AppleProappsManufacturer"))
        or _str(exif.get("QuickTime:Make"))
    )
    sidecar.camera.model = (
        _str(exif.get("IFD0:Model"))
        or _str(exif.get("Keys:AppleProappsModelname"))
        or _str(exif.get("QuickTime:Model"))
    )
    # ファームウェアは Software タグ (IFD0:Software / QuickTime:Software) からのみ取得.
    # FujiFilm:Version ("0130" 等) はファームウェアではなく、ExifTool タグ 0x0000 =
    # MakerNote の書式バージョンなので流用しない:
    #   - GFX ETERNA 55 と GFX100 II が同一の "0130" を返す (別機種が同じファームの
    #     はずがない = 共通の書式版数)
    #   - GFX100 II のファーム版数は公式で 1.00/1.03/1.10/1.11/1.20→2.00… であり
    #     "1.30" は実在しない
    # ETERNA / GFX100 II とも MOV には読み取れる Software タグが無いため firmware は
    # 空になる (MXF は RDD18 Encoded_Application_Version から別途取得する).
    fw = _str(exif.get("IFD0:Software")) or _str(exif.get("QuickTime:Software"))
    sidecar.camera.firmware = fw

    sidecar.exposure.iso = _to_int(exif.get("ExifIFD:ISO"))
    sidecar.exposure.f_number = _to_float(exif.get("ExifIFD:FNumber"))
    sidecar.exposure.shutter_time_sec = _str(exif.get("ExifIFD:ExposureTime"))
    sidecar.exposure.metering_mode = _str(exif.get("ExifIFD:MeteringMode"))

    sidecar.datetime.datetime_original = _str(
        exif.get("ExifIFD:DateTimeOriginal")
    ) or _str(exif.get("QuickTime:CreateDate"))
    sidecar.datetime.offset_time = _str(
        exif.get("ExifIFD:OffsetTimeOriginal")
    ) or _str(exif.get("ExifIFD:OffsetTime"))

    # FUJIFILM MakerNote
    sidecar.camera.internal_serial = _str(exif.get("FujiFilm:InternalSerialNumber"))
    sidecar.develop_fujifilm.film_mode = _str(exif.get("FujiFilm:FilmMode"))
    sidecar.develop_fujifilm.highlight_tone = _to_int(exif.get("FujiFilm:HighlightTone"))
    sidecar.develop_fujifilm.shadow_tone = _to_int(exif.get("FujiFilm:ShadowTone"))
    sidecar.develop_fujifilm.sharpness = _to_int(exif.get("FujiFilm:Sharpness"))
    # Saturation は通常 -4〜+4 の数値だが、B&W FilmSimulation 時は識別コード文字列に置換.
    _sat_raw = _str(exif.get("FujiFilm:Saturation"))
    sidecar.develop_fujifilm.saturation = _to_int(_sat_raw)
    sidecar.develop_fujifilm.noise_reduction = _to_int(exif.get("FujiFilm:NoiseReduction"))
    sidecar.develop_fujifilm.grain_effect_roughness = _str(
        exif.get("FujiFilm:GrainEffectRoughness")
    )
    sidecar.develop_fujifilm.quality = _str(exif.get("FujiFilm:Quality"))

    sidecar.white_balance.mode = _str(exif.get("FujiFilm:WhiteBalance"))
    # NOTE: GFX100 II MOV では Kelvin モードでも実数値タグが書かれない (HW 仕様).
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

    # ガンマ／色域: Apple ProApps Customcolor を一次情報源とし、
    # 取れない場合は VideoRecordingMode (FUJIFILM 0x3804) からフォールバック.
    apple_color = _str(exif.get("Keys:AppleProappsCustomcolor"))
    gamma, gamut = _normalize_gamma_from_apple_proapps(apple_color)
    if gamma is None:
        gamma, gamut = _normalize_gamma_from_video_recording_mode(
            sidecar.picture_mode.video_recording_mode_raw
        )
    sidecar.picture_mode.gamma = gamma
    sidecar.picture_mode.gamut = gamut

    # log 撮影時の FilmMode はカメラが書き込むダミー値 (GFX100 II では "Provia" 固定、
    # GFX ETERNA 55 では "Eterna" 固定) で実態を反映しないため None 化.
    if gamma and gamma.startswith("F-Log"):
        sidecar.develop_fujifilm.film_mode = None

    # B&W / Sepia FilmSimulation の Saturation 識別コードから FilmMode 名を逆引き.
    if sidecar.develop_fujifilm.film_mode is None:
        bw_sim = _decode_bw_simulation(_sat_raw)
        if bw_sim is not None:
            sidecar.develop_fujifilm.film_mode = bw_sim

    # FUJIFILM 私的タグ 0x3825 (RecordingFormat: GF / Premista / 35mm / Anamorphic / Super35)
    rf_raw = exif.get("FujiFilm:FujiFilm_0x3825")
    if rf_raw is not None:
        try:
            v = int(rf_raw)
            sidecar.picture_mode.recording_format = {
                2049: "GF",
                2050: "Premista",
                2051: "35mm",
                2052: "Anamorphic",
                2053: "Super35",
            }.get(v)
        except (TypeError, ValueError):
            pass

    # Lens: GFX100 II MOV は LensModel タグが無いので LensInfo を流用.
    # GF プレフィックス等の加工はせず、メタデータ純度を優先 ("50mm f/3.5" のまま).
    lens_info = _str(exif.get("ExifIFD:LensInfo"))
    sidecar.lens.make = _str(exif.get("ExifIFD:LensMake")) or _str(
        exif.get("QuickTime:LensMake")
    )
    sidecar.lens.model = (
        _str(exif.get("ExifIFD:LensModel"))
        or _str(exif.get("QuickTime:LensModel"))
        or lens_info
    )
    sidecar.lens.info_range = _str(exif.get("Composite:LensID")) or lens_info
    sidecar.lens.min_focal_length_mm = _to_float(exif.get("FujiFilm:MinFocalLength"))
    sidecar.lens.max_focal_length_mm = _to_float(exif.get("FujiFilm:MaxFocalLength"))
    sidecar.lens.max_aperture_at_min = _to_float(
        exif.get("FujiFilm:MaxApertureAtMinFocal")
    )
    sidecar.lens.max_aperture_at_max = _to_float(
        exif.get("FujiFilm:MaxApertureAtMaxFocal")
    )
    # プライムレンズ (min==max) なら DaVinci Resolve "Focal Point (mm)" 用の actual を埋める.
    if (
        sidecar.lens.min_focal_length_mm is not None
        and sidecar.lens.max_focal_length_mm is not None
        and sidecar.lens.min_focal_length_mm == sidecar.lens.max_focal_length_mm
    ):
        sidecar.lens.actual_focal_length_mm = sidecar.lens.min_focal_length_mm
    sidecar.lens.peripheral_lighting_correction = _str(
        exif.get("FujiFilm:PeripheralLighting")
    )

    sidecar.focus.focus_warning = _str(exif.get("FujiFilm:FocusWarning"))
    sidecar.focus.blur_warning = _str(exif.get("FujiFilm:BlurWarning"))
    sidecar.exposure.exposure_warning = _str(exif.get("FujiFilm:ExposureWarning"))

    sidecar.stabilization.image_stabilization = _str(
        exif.get("FujiFilm:ImageStabilization")
    )


# Atomos ProRes RAW の中間 OETF / Gamut 識別子を、他パーサと統一した表記へ正規化.
_ATOMOS_OETF_MAP: dict[str, str] = {
    "flog2": "F-Log2",
    "flog2c": "F-Log2",  # OETF は F-Log2 と同一 ("C" は色域 = F-Gamut C、gamut 側で表現)
    "flog": "F-Log",
    "hlg": "HLG",
    "linear": "Linear",
}
_ATOMOS_GAMUT_MAP: dict[str, str] = {
    "bt2020": "BT.2020",
    "bt709": "Rec.709",
    "fgamut": "F-Gamut",
    "f-gamut": "F-Gamut",
    "fujifilmraw": "Fujifilm RAW",
}


def _is_atomos_prores_raw(exif: dict[str, Any]) -> bool:
    """外部レコーダー (Atomos) 収録の ProRes RAW かどうかを判定する.

    この種のファイルは FujiFilm MakerNote を持たず、メタデータが Apple ProApps /
    SMPTE RDD18 / Atomos RAW の各名前空間 (ExifTool の Keys グループ) に入る.
    """
    if any(k.startswith("FujiFilm:") for k in exif):
        return False
    for k, v in exif.items():
        if "CompressorName" in k and v and "ProRes RAW" in str(v):
            return True
    return any(
        k.startswith("Keys:AtomosRaw") or k.startswith("Keys:OrgSmpteRdd18")
        for k in exif
    )


def _map_atomos_prores_raw(exif: dict[str, Any], sidecar: Sidecar) -> None:
    """Atomos ProRes RAW から取得可能なメタデータを Sidecar に詰める.

    FujiFilm MakerNote が無いため develop_fujifilm / focus / レンズ詳細 /
    firmware / internal_serial は埋まらない (ファイルに存在しない). 露出・
    レンズ名・解像度・RAW 現像ヒント (中間 OETF/Gamut) どまりの薄い Sidecar.
    """
    sidecar.container.format = _str(exif.get("File:FileType")) or "QuickTime"
    sidecar.container.duration_sec = _to_float(exif.get("QuickTime:Duration"))

    sidecar.camera.make = _str(exif.get("Keys:AppleProappsManufacturer")) or "Fujifilm"
    sidecar.camera.model = _str(exif.get("Keys:AppleProappsModelname"))

    sidecar.exposure.iso = _to_int(exif.get("Keys:OrgSmpteRdd18CameraIsosensitivity"))
    # F 値は ProApps のクリーンな数値を優先. RDD18 値は "F3.5" 形式なので F を除去.
    sidecar.exposure.f_number = _to_float(exif.get("Keys:AppleProappsExifExifFNumber"))
    if sidecar.exposure.f_number is None:
        rdd_f = _str(exif.get("Keys:OrgSmpteRdd18LensIrisfnumber"))
        if rdd_f:
            sidecar.exposure.f_number = _to_float(rdd_f.lstrip("Ff").strip())
    # ProRes RAW はシャッター「角度」のみ保持 ("512.0deg"). DaVinci Resolve 標準
    # "Shutter Angle" 欄にそのまま流れる.
    sidecar.exposure.shutter_angle_deg = _to_float(
        exif.get("Keys:OrgSmpteRdd18CameraShutterspeedAngle")
    )
    sidecar.white_balance.color_temperature_k = _to_int(
        exif.get("Keys:OrgSmpteRdd18CameraWhitebalance")
    )

    sidecar.lens.model = _str(
        exif.get("Keys:AppleProappsExifExifAuxLensModel")
    ) or _str(exif.get("Keys:OrgSmpteRdd18LensLensattributes"))

    # RAW 現像の前提 (中間ワーキング空間). MakerNote のガンマ/色域は無いので
    # これを picture_mode の gamma/gamut に充てる.
    oetf = _str(exif.get("Keys:AtomosRawIntermediateOetf"))
    if oetf:
        sidecar.picture_mode.gamma = _ATOMOS_OETF_MAP.get(oetf.lower(), oetf)
    gamut = _str(exif.get("Keys:AtomosRawIntermediateGamut"))
    if gamut:
        sidecar.picture_mode.gamut = _ATOMOS_GAMUT_MAP.get(gamut.lower(), gamut)

    sidecar.datetime.datetime_original = _str(exif.get("QuickTime:CreateDate"))


def _fill_video_from_ffprobe(mov_path: Path, sidecar: Sidecar) -> None:
    """ffprobe で映像ストリームを特定し、video ブロックを補完する.

    ffprobe は映像ストリームをトラック順に依存せず自動選択するため、
    映像=Track1 のプロキシも、音声=Track1 / 映像=Track2 の ProRes RAW も
    同じ経路で扱える. color_range (= DaVinci Resolve "Data Level") と
    bit_depth (実コンポーネント深度) はここを一次情報源とする.
    既に exiftool で埋まっている項目は上書きしない (codec 名等は CompressorName を優先).
    """
    try:
        probe = _run_ffprobe(mov_path)
    except Exception:
        return
    vstream = None
    for s in probe.get("streams", []):
        if s.get("codec_type") == "video":
            vstream = s
            break
    if vstream is None:
        return

    v = sidecar.video
    if v.codec is None:
        v.codec = _str(vstream.get("codec_long_name")) or _str(
            vstream.get("codec_name")
        )
    if v.width is None:
        v.width = _to_int(vstream.get("width"))
    if v.height is None:
        v.height = _to_int(vstream.get("height"))
    # bit_depth は ffprobe の実コンポーネント深度を優先 (exiftool の RGB 合計bit を是正).
    bd = _to_int(vstream.get("bits_per_raw_sample"))
    if bd:
        v.bit_depth = bd
    if v.chroma is None:
        v.chroma = _str(vstream.get("pix_fmt"))
    # color_range → DaVinci Resolve "Data Level" (Video=Limited / Full). unknown は None のまま.
    cr = vstream.get("color_range")
    if cr == "tv":
        v.color_range = "Limited"
    elif cr == "pc":
        v.color_range = "Full"
    if v.color_primaries is None:
        v.color_primaries = _str(vstream.get("color_primaries"))
    if v.matrix_coefficients is None:
        v.matrix_coefficients = _str(vstream.get("color_space"))
    if sidecar.container.framerate is None:
        r = vstream.get("r_frame_rate")
        if r and "/" in r:
            num, den = r.split("/")
            if int(den) != 0:
                fr = int(num) / int(den)
                sidecar.container.framerate = f"{fr:.3f}"
                if sidecar.sensor.capture_framerate is None:
                    sidecar.sensor.capture_framerate = sidecar.container.framerate


def _derive_shutter_time_from_angle(sidecar: Sidecar) -> None:
    """シャッター「時間」が無く「角度」がある場合、収録 FPS から換算して補完する.

    シャッター時間 = 角度 ÷ (360 × FPS). ProRes RAW のように角度しか持たない
    素材で、DaVinci Resolve に分かりやすいシャッタースピード (1/N 秒) を表示するため.
    実測の shutter_time_sec が既にある通常クリップは上書きしない.
    """
    if sidecar.exposure.shutter_time_sec:
        return
    angle = sidecar.exposure.shutter_angle_deg
    fps = _to_float(sidecar.container.framerate)
    if not angle or not fps or fps <= 0:
        return
    t = angle / (360.0 * fps)
    if t <= 0:
        return
    if t >= 1:
        sidecar.exposure.shutter_time_sec = f"{t:.2f}"
    else:
        sidecar.exposure.shutter_time_sec = f"1/{round(1.0 / t)}"


def parse(mov_path: Path) -> Sidecar:
    """MOV ファイルからメタデータを抽出し Sidecar を返す.

    FujiFilm MakerNote の有無で 2 経路に分岐する:
      - 通常 MOV / プロキシ (MakerNote あり) → _map_fujifilm_mov
      - Atomos ProRes RAW (MakerNote なし)   → _map_atomos_prores_raw
    どちらの経路でも最後に ffprobe で video ブロックを補完する.
    """
    mov_path = Path(mov_path)
    if not mov_path.is_file():
        raise FileNotFoundError(f"MOV file not found: {mov_path}")

    sidecar = Sidecar(source_file=mov_path.name)
    exif = _run_exiftool(mov_path)

    if _is_atomos_prores_raw(exif):
        _map_atomos_prores_raw(exif, sidecar)
    else:
        _map_fujifilm_mov(exif, sidecar)

    _fill_video_from_ffprobe(mov_path, sidecar)
    # FPS が確定した後で、角度しか無いクリップにシャッタースピードを換算補完.
    _derive_shutter_time_from_angle(sidecar)
    return sidecar
