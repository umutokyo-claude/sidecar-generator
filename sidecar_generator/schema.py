"""統一サイドカースキーマ. MXF / MOV どちらの抽出経路でも同じ JSON 形式で出力する."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

from . import __tool_name__, __version__

SCHEMA_VERSION = "1.0"


@dataclass
class Container:
    format: str | None = None
    duration_sec: float | None = None
    framerate: str | None = None
    bitrate_mbps: float | None = None


@dataclass
class Video:
    codec: str | None = None
    width: int | None = None
    height: int | None = None
    bit_depth: int | None = None
    chroma: str | None = None
    color_range: str | None = None
    color_primaries: str | None = None
    matrix_coefficients: str | None = None
    transfer_characteristic_ul: str | None = None
    transfer_characteristic_hint: str | None = None


@dataclass
class Audio:
    codec: str | None = None
    sample_rate: int | None = None
    channels: int | None = None


@dataclass
class Timecode:
    first: str | None = None
    last: str | None = None


@dataclass
class Camera:
    make: str | None = None
    model: str | None = None
    firmware: str | None = None
    internal_serial: str | None = None


@dataclass
class Exposure:
    mode: str | None = None
    iso: int | None = None
    sensitivity_type: str | None = None
    f_number: float | None = None
    t_number: float | None = None
    shutter_angle_deg: float | None = None
    shutter_time_sec: str | None = None
    exposure_compensation: float | None = None
    metering_mode: str | None = None
    nd_filter: str | None = None
    exposure_warning: str | None = None


@dataclass
class WhiteBalance:
    mode: str | None = None
    auto_mode: str | None = None
    color_temperature_k: int | None = None


@dataclass
class DevelopFujifilm:
    film_mode: str | None = None
    highlight_tone: int | None = None
    shadow_tone: int | None = None
    sharpness: int | None = None
    saturation: int | None = None
    noise_reduction: int | None = None
    grain_effect_roughness: str | None = None
    quality: str | None = None


@dataclass
class PictureMode:
    picture_mode: str | None = None
    focus_mode: str | None = None
    auto_bracketing: str | None = None
    video_recording_mode_raw: str | None = None
    video_compression_raw: str | None = None
    # 実態のガンマ／色域 (video_recording_mode_raw を正規化して導出).
    # 例: gamma="F-Log2", gamut="F-Gamut C" (F-Log2 C モード)
    gamma: str | None = None
    gamut: str | None = None
    # センサークロップモード (Width x Height のルックアップで推定).
    # 例: "GF" / "Premista" / "35mm" / "Anamorphic" / "Super35"
    recording_format: str | None = None


@dataclass
class Focus:
    af_area_setting: str | None = None
    focus_position_m: float | None = None
    focus_warning: str | None = None
    blur_warning: str | None = None


@dataclass
class Lens:
    make: str | None = None
    model: str | None = None
    info_range: str | None = None
    min_focal_length_mm: float | None = None
    max_focal_length_mm: float | None = None
    max_aperture_at_min: float | None = None
    max_aperture_at_max: float | None = None
    actual_focal_length_mm: float | None = None
    electrical_extender_pct: int | None = None
    peripheral_lighting_correction: str | None = None


@dataclass
class Stabilization:
    image_stabilization: str | None = None


@dataclass
class Sensor:
    readout_mode: str | None = None
    capture_framerate: str | None = None


@dataclass
class DateTimeInfo:
    datetime_original: str | None = None
    offset_time: str | None = None
    subsec_time: str | None = None


@dataclass
class Sidecar:
    schema_version: str = SCHEMA_VERSION
    generator: str = f"{__tool_name__} v{__version__}"
    generated_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc)
        .astimezone()
        .replace(microsecond=0)
        .isoformat()
    )
    source_file: str = ""
    container: Container = field(default_factory=Container)
    video: Video = field(default_factory=Video)
    audio: Audio = field(default_factory=Audio)
    timecode: Timecode = field(default_factory=Timecode)
    camera: Camera = field(default_factory=Camera)
    exposure: Exposure = field(default_factory=Exposure)
    white_balance: WhiteBalance = field(default_factory=WhiteBalance)
    develop_fujifilm: DevelopFujifilm = field(default_factory=DevelopFujifilm)
    picture_mode: PictureMode = field(default_factory=PictureMode)
    focus: Focus = field(default_factory=Focus)
    lens: Lens = field(default_factory=Lens)
    stabilization: Stabilization = field(default_factory=Stabilization)
    sensor: Sensor = field(default_factory=Sensor)
    datetime: DateTimeInfo = field(default_factory=DateTimeInfo)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
