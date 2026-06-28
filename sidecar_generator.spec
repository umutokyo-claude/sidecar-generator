# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec — Sidecar Generator .app.

ビルド: pyinstaller sidecar_generator.spec --noconfirm
出力:   dist/Sidecar Generator.app
"""
import re
from pathlib import Path

from PyInstaller.utils.hooks import collect_all

HERE = Path(SPECPATH).resolve()

# バージョンは sidecar_generator/__init__.py の __version__ を唯一の正とし、plist に同期する.
APP_VERSION = re.search(
    r'__version__\s*=\s*"([^"]+)"',
    (HERE / "sidecar_generator" / "__init__.py").read_text(encoding="utf-8"),
).group(1)

# 同梱バイナリ (Contents/Resources/<dst>/ に配置される).
# (src, dst) で src がディレクトリならその中身を dst にコピー、ファイルなら dst 配下に置く.
vendor_datas = [
    (str(HERE / "vendor" / "exiftool"), "bin/exiftool"),
    (str(HERE / "vendor" / "mediainfo" / "mediainfo"), "bin/mediainfo"),
    (str(HERE / "vendor" / "ffprobe"), "bin"),
    (str(HERE / "vendor" / "README.md"), "bin"),
]

# PySide6 hook が見落とすことがある plugin (platforms, imageformats 等) を網羅.
pyside_datas, pyside_binaries, pyside_hidden = collect_all("PySide6")

# gui.py は QtCore / QtGui / QtWidgets しか import しない. collect_all("PySide6") は
# QtWebEngine (単独で 150MB 超) や QtQuick/Qml/3D/Multimedia/Charts/Pdf/Designer 等の
# 巨大モジュールも一括同梱するため、未使用フレームワークを名前で除去してサイズを削減する.
# QtCore/QtGui/QtWidgets 本体・platforms(libqcocoa)・imageformats 等はこの名前一覧に
# 一致しないので残る. hiddenimports からも同名モジュールを落とし、再解析での再混入を防ぐ.
_PYSIDE_EXCLUDE = (
    "QtWebEngine", "QtWebEngineCore", "QtWebEngineWidgets", "QtWebEngineQuick",
    "QtWebChannel", "QtWebSockets", "QtWebView",
    "QtQuick", "QtQuick3D", "QtQuickWidgets", "QtQuickControls2", "QtQuickTemplates2",
    "QtQml", "QtQmlModels", "QtQmlWorkerScript",
    "Qt3D", "Qt3DCore", "Qt3DRender", "Qt3DInput", "Qt3DLogic", "Qt3DAnimation",
    "Qt3DExtras", "Qt3DQuick",
    "QtMultimedia", "QtMultimediaWidgets", "QtSpatialAudio",
    "QtCharts", "QtDataVisualization", "QtGraphs",
    "QtPdf", "QtPdfWidgets",
    "QtDesigner", "QtHelp", "QtUiTools",
    "QtPositioning", "QtLocation", "QtSensors", "QtBluetooth", "QtNfc",
    "QtSerialPort", "QtSerialBus", "QtCharts",
    "QtSql", "QtTest", "QtScxml", "QtStateMachine", "QtRemoteObjects",
    "QtShaderTools",
)


def _pyside_keep(entry):
    # collect_all のタプルは (source_path, dest_dir). source/dest 両方の各パス成分が
    # 除外モジュール名で始まる場合に落とす (QtQuick → QtQuickControls2Imagine.framework /
    # QtQuick3DRuntimeRender.framework 等の派生フレームワークまで前方一致で除去).
    # macOS の plugin/dylib は libq... 形式で大文字 Qt 始まりでないため誤爆しない.
    for path in (str(entry[0]), str(entry[1])):
        for part in path.split("/"):
            if any(part.startswith(mod) for mod in _PYSIDE_EXCLUDE):
                return False
    return True


pyside_datas = [d for d in pyside_datas if _pyside_keep(d)]
pyside_binaries = [b for b in pyside_binaries if _pyside_keep(b)]
pyside_hidden = [h for h in pyside_hidden
                 if not any(h == "PySide6." + mod or h.startswith("PySide6." + mod + ".")
                            for mod in _PYSIDE_EXCLUDE)]

a = Analysis(
    ["gui.py"],
    pathex=[str(HERE)],
    binaries=pyside_binaries,
    datas=vendor_datas + pyside_datas,
    hiddenimports=[
        "sidecar_generator",
        "sidecar_generator.binaries",
        "sidecar_generator.extractor",
        "sidecar_generator.mov_parser",
        "sidecar_generator.mxf_parser",
        "sidecar_generator.schema",
        "sidecar_generator.sidecar_writer",
    ] + pyside_hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # collect_all のフィルタだけでは PyInstaller の PySide6 標準フックが QtWebEngineCore
    # (単独 216MB) 等の Qt フレームワークを独自に再収集してしまう. モジュール解析段階で
    # 除外し、フックそのものを走らせないことで初めてフレームワークが同梱されなくなる.
    excludes=[f"PySide6.{m}" for m in _PYSIDE_EXCLUDE],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="sidecar-generator",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="sidecar-generator",
)

icon_path = HERE / "Resources" / "AppIcon.icns"

app = BUNDLE(
    coll,
    name="Sidecar Generator.app",
    icon=str(icon_path) if icon_path.exists() else None,
    bundle_identifier="com.umutokyo.sidecar-generator",
    info_plist={
        "CFBundleName": "Sidecar Generator",
        "CFBundleDisplayName": "Sidecar Generator",
        "CFBundleShortVersionString": APP_VERSION,
        "CFBundleVersion": APP_VERSION,
        "NSHighResolutionCapable": True,
        "LSMinimumSystemVersion": "12.0",
        "LSApplicationCategoryType": "public.app-category.video",
    },
)
