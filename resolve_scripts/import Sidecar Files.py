"""import Sidecar Files — DaVinci Resolve Workspace Script・通常版

Sharpness / Noise Reduction を内部値 +4 でカメラ UI 値に変換して書き込む.
無補正版 "import original Sidecar Files.py" とはフラグ APPLY_UI_OFFSET の値だけが異なる.
各ファイルは自己完結 (共通コア import なし)、編集時は両者の内容を同期すること.

実行: Workspace > Scripts > Edit > import Sidecar Files
"""

import json
import os
import re
import sys

# ---------- 動作切替フラグ ----------
# True  : Sharpness / Noise Reduction の内部値に +4 してカメラ UI 値に変換する.
# False : メタデータの生値 (ExifTool が読む値, 例 -4) をそのまま書き込む.
# 起動スクリプト側で import 後に上書きする想定 (例: core.APPLY_UI_OFFSET = False).
APPLY_UI_OFFSET = True

# ── import-script version (App=sidecar_generator の版とは独立) ──
# 改変ごとに SCRIPT_VERSION のパッチを +1 し changelog に1行追記する.
# DaVinci Resolve のバグは import 改変に直結するため、起動時に版を必ず出力する.
SCRIPT_NAME = "import Sidecar Files"
SCRIPT_VERSION = "1.0.2"
SCRIPT_REV_DATE = "2026-06-25"
# changelog:
#   1.0.0 2026-06-22 版管理開始(基準). 現状反映済: Color Range修正/bulk撤去/
#         数値ガード / build_aperture(T値 .1f) / build_stabilization(IS=OIS/IBIS整形)
#   1.0.1 2026-06-22 Sharpness/NR の +4 UI 補正を camera.model=ETERNA 限定にゲート(他FUJIFILM機の誤補正解消)
#   1.0.2 2026-06-25 Mon Color Space 廃止(ARRI由来の記述メタ欄の流用・業界標準でないため). 標準写像・build_color_space_combined・合成キー注入を削除


# ---------- DaVinci Resolve API 取得 ----------


def get_resolve():
    """Resolve のオブジェクト取得 (Workspace Script 経由なら globals に 'resolve' がある)."""
    if "resolve" in globals():
        return globals()["resolve"]
    # スタンドアロン実行向けフォールバック
    try:
        import DaVinciResolveScript as dvr_script

        return dvr_script.scriptapp("Resolve")
    except Exception:
        return None


# ---------- フィールドマッピング ----------

# NOTE: 取得できなかった値は "N/A" 等のプレースホルダで絶対に書かず、必ずスキップする.
# DaVinci Resolve のメタデータフィールドは標準/Custom 問わず多数が数値型ビルトインと同名衝突し、
# 非数値文字列を SetMetadata するとネイティブ crash する (Python 例外で捕捉不可).
# 確認済み衝突: Color Temperature / Focal Length / Focus Position / Sharpness /
# ISO Sensitivity 等 — 名前を変えても次の数値型が次々現れるモグラ叩きになる.
# → v0.1.40-42 と v0.1.44 の 2 度の試行で N/A 表記は安全に実装不能と確定. null/空は全スキップ.

# 標準フィールド (DaVinci Resolve Inspector の Metadata パネルで認識される一般的なキー)
# DaVinci Resolve のメタデータキー名は実装に揺れがあるため、Studio で SetMetadata した
# 際に標準セクションに表示されるキーをここに並べる。認識されない場合はカスタム扱いに
# なるだけで実害はない。
STANDARD_FIELD_MAP = [
    # (DaVinci Resolve metadata key, sidecar JSON path)
    # 注: DaVinci Resolve の標準メタデータキー名は Inspector 表示と完全一致 (大小・記号含む)
    ("Camera Manufacturer", "camera.make"),
    ("Camera Type", "camera.model"),
    ("Camera Serial #", "camera.internal_serial"),
    ("Camera FPS", "sensor.capture_framerate"),
    ("Camera Format", "container.format"),
    ("Shutter Angle", "exposure.shutter_angle_deg"),
    ("Camera Aperture", "exposure.f_number"),
    ("White Point (Kelvin)", "white_balance.color_temperature_k"),
    # NOTE: White Balance Tint は本来 G/M 補正値の欄。WB モード名を
    # ここに書くと "Kelvin" 等の文字列が誤入する (FUJIFILM_WhiteBalanceMode
    # カスタム枠で別途出している)。実数値の Tint タグは現状未取得。
    ("Lens Type", "lens.model"),
    ("Lens Number", "lens.info_range"),
    ("Lens Notes", "lens.peripheral_lighting_correction"),
    ("Focal Point (mm)", "lens.actual_focal_length_mm"),
    ("Distance", "focus.focus_position_m"),
    ("Filter", "exposure.nd_filter"),
    ("Comments", "_summary"),
    # NOTE: ISO / Shutter Speed / Camera Firmware / Date Recorded / ND Filter は
    # Custom フィールドと同名のため標準側を削除. 同名キーで SetMetadata を 2 回
    # 呼ぶと標準側に先取りされ Custom タブには値が流れない.
]

# Custom フィールド (DaVinci Resolve の Project Settings → Metadata → Custom Metadata で
# 事前登録した 18 項目に書き込む。Field Name は完全一致が必要).
# DaVinci Resolve の SetMetadata API は登録済みフィールドにしか値を書けないため、
# 各ユーザーが DaVinci Resolve 側で同名のカスタムフィールドを作成しておく必要がある.
CUSTOM_FIELD_MAP = [
    ("Look", "_look"),                          # FilmSimulation / Gamma / Gamut 集約
    ("Recording Format", "picture_mode.recording_format"),
    ("Camera Model", "camera.model"),
    ("Lens Model", "lens.model"),
    ("ISO Sensitivity", "exposure.iso"),         # 標準 "ISO" との衝突を避けるためリネーム
    ("Aperture", "_aperture"),                  # 通常は F 値、シネマレンズなら T 値
    ("Shutter", "exposure.shutter_time_sec"),    # 標準 "Shutter Speed" との衝突を避けるためリネーム
    ("Color Temperature", "white_balance.color_temperature_k"),
    ("Focal Length", "lens.actual_focal_length_mm"),
    ("Focus Position", "focus.focus_position_m"),
    ("Camera Serial", "camera.internal_serial"),
    ("Firmware", "camera.firmware"),             # 標準 "Camera Firmware" との衝突を避けるためリネーム
    ("Internal ND", "exposure.nd_filter"),       # 標準 "ND Filter" との衝突 + 機種特性 (連続可変 ND) を反映してリネーム
    ("AF Area Setting", "focus.af_area_setting"),
    ("Sharpness", "_sharpness_ui"),              # APPLY_UI_OFFSET=True なら内部値 +4 でカメラ UI 値に変換
    ("Noise Reduction", "_nr_ui"),               # 同上
    ("Peripheral Lighting", "lens.peripheral_lighting_correction"),
    ("Image Stabilization", "_stabilization"),
]


def dotted_get(d, path):
    """'a.b.c' のドット記法で dict から値を取り出す."""
    parts = path.split(".")
    cur = d
    for p in parts:
        if isinstance(cur, dict) and p in cur:
            cur = cur[p]
        else:
            return None
    return cur


def build_summary(sc):
    """Comments 用の 1 行サマリ (Inspector の Comments 欄に入る).

    FUJIFILM 独自項目 (FilmMode 等) は Camera Notes 側に集約し、
    Comments には汎用的な撮影情報のみを残す.
    """
    cam = sc.get("camera", {})
    exp = sc.get("exposure", {})
    lens = sc.get("lens", {})
    parts = []
    if cam.get("model"):
        parts.append(cam["model"])
    if exp.get("iso") is not None:
        parts.append(f"ISO {exp['iso']}")
    if exp.get("f_number") is not None:
        parts.append(f"F{exp['f_number']}")
    if exp.get("shutter_time_sec"):
        parts.append(f"{exp['shutter_time_sec']}s")
    if lens.get("model"):
        parts.append(lens["model"])
    return " · ".join(parts)


_FILM_MODE_SHORT_RE = re.compile(r"\(([^)]+)\)\s*$")


def normalize_film_mode(fm):
    """ExifTool の冗長な FilmMode 表記から短縮名を取り出す.

    例:
      "F0/Standard (Provia)"           -> "Provia"
      "F1/Studio Portrait (Astia)"     -> "Astia"
      "F2/Fujichrome (Velvia)"         -> "Velvia"
      "ACROS+R" / "Monochrome" 等は変更なし (既に正規化済)
    """
    if not fm:
        return fm
    m = _FILM_MODE_SHORT_RE.search(fm)
    if m:
        return m.group(1).strip()
    return fm


def build_look(sc):
    """Custom "Look" 欄.

    - FilmSimulation 名がある (非 log 撮影): 短縮名のみ (例: "Provia", "Monochrome").
    - FilmSimulation が抑制されている (log 撮影): "Gamma / Gamut" (例: "F-Log2 / F-Gamut C").
    """
    fujifilm = (sc.get("develop_fujifilm") or sc.get("develop_fuji") or {})
    pic = sc.get("picture_mode", {})
    fm = fujifilm.get("film_mode")
    if fm:
        return normalize_film_mode(fm)
    g = pic.get("gamma")
    cg = pic.get("gamut")
    parts = []
    if g:
        parts.append(g)
    if cg:
        parts.append(cg)
    return " / ".join(parts)


def build_sharpness_ui(sc):
    """Custom "Sharpness" 欄に書き込む値.

    GFX ETERNA 55 は Sharpness をカメラ UI 値 -4 の内部値で記録する (他 FUJIFILM 機は別挙動のため model=ETERNA のときだけ +4).
    APPLY_UI_OFFSET=True のときだけ +4 してカメラ UI 値に揃える.
    False のときはメタデータ生値 (例 -4) をそのまま返す.
    """
    v = (sc.get("develop_fujifilm") or sc.get("develop_fuji") or {}).get("sharpness")
    if v is None:
        return None
    model = (sc.get("camera") or {}).get("model") or ""
    apply_offset = APPLY_UI_OFFSET and "ETERNA" in model.upper()
    return v + 4 if apply_offset else v


def build_nr_ui(sc):
    """Custom "Noise Reduction" 欄に書き込む値.

    Noise Reduction も Sharpness と同じ内部/UI オフセット (+4).
    APPLY_UI_OFFSET=True のときだけ +4 する. False なら生値のまま.
    """
    v = (sc.get("develop_fujifilm") or sc.get("develop_fuji") or {}).get("noise_reduction")
    if v is None:
        return None
    model = (sc.get("camera") or {}).get("model") or ""
    apply_offset = APPLY_UI_OFFSET and "ETERNA" in model.upper()
    return v + 4 if apply_offset else v


def build_stabilization(sc):
    """Custom "Image Stabilization" 欄: exiftool 生値 (種類; 状態; 数値) を
    業界標準語彙 (レンズ内=OIS / ボディ内=IBIS) の簡潔表示へ整形する.
    例 "OIS Lens; Off; 0" -> "OIS Off" / "Sensor-shift; On (mode 1, continuous); 0" -> "IBIS On".
    第3要素 (常に 0・意味未定義) は捨てる. 未知の種類は生値のまま残す.
    """
    raw = (sc.get("stabilization") or {}).get("image_stabilization")
    if not raw:
        return ""
    parts = [p.strip() for p in str(raw).split(";")]
    kind_raw = parts[0] if len(parts) > 0 else ""
    state_raw = parts[1] if len(parts) > 1 else ""
    kind_map = {
        "optical": "OIS",
        "ois lens": "OIS",
        "sensor-shift": "IBIS",
        "digital": "DIS",
        "none": "",
    }
    kind = kind_map.get(kind_raw.lower(), kind_raw)
    sl = state_raw.lower()
    if sl.startswith("on"):
        state = "On"
    elif sl.startswith("off"):
        state = "Off"
    else:
        state = state_raw
    return f"{kind} {state}".strip()


def build_aperture(sc):
    """Custom "Aperture" 欄: シネマレンズ装着時は T 値、それ以外は F 値.

    FUJIFILM の MakerNote は GF レンズ (シネマレンズではない) でも t_number に
    256.0 等のセンチネル値を書く. T 値が現実的範囲 (T1.0〜T22 程度) を
    超える場合はシネマレンズではないと判断し f_number を使う.
    """
    exp = sc.get("exposure", {})
    t = exp.get("t_number")
    if t is not None and 0 < t < 64:
        return f"T{t:.1f}"
    f = exp.get("f_number")
    if f is not None:
        return f
    return ""


# ---------- メディアプール走査 ----------


def collect_all_clips_recursive(folder):
    """Folder 配下のクリップを再帰的に収集."""
    clips = list(folder.GetClipList() or [])
    for sub in folder.GetSubFolderList() or []:
        clips.extend(collect_all_clips_recursive(sub))
    return clips


def find_sidecar(file_path):
    """クリップのファイルパスから同名サイドカー (.json 付き) を探す."""
    if not file_path:
        return None
    # Sidecar Generator の規約: xxx.MXF -> xxx.MXF.json (拡張子を二重化)
    candidate = file_path + ".json"
    if os.path.isfile(candidate):
        return candidate
    # 念のため別形式も試す
    base, _ = os.path.splitext(file_path)
    alt = base + ".json"
    if os.path.isfile(alt):
        return alt
    return None


# === 数値型ビルトイン保護ガード (2026-06-21) ===
# 下記は DaVinci Resolve の数値型ビルトイン (または同名で衝突する Custom) フィールド.
# 非数値文字列を SetMetadata するとネイティブ crash する (6/17-18 の "N/A" 事故で実証).
# 取得不能等で非数値が来たら書き込みをスキップし、DB 汚染と crash の再発を防ぐ.
NUMERIC_BUILTIN_FIELDS = {
    "Camera FPS", "Shutter Angle", "Camera Aperture", "White Point (Kelvin)",
    "Focal Point (mm)", "Distance", "Color Temperature", "Focal Length",
    "Focus Position", "ISO Sensitivity", "Sharpness", "Noise Reduction",
}


def _is_numeric(s):
    try:
        float(str(s))
        return True
    except (TypeError, ValueError):
        return False


def apply_metadata(clip, sidecar_dict, verbose=False):
    """1 クリップに対してサイドカー dict から SetMetadata を順次実行.

    Custom 18 項目への書き込みは DaVinci Resolve API の挙動が不安定なため、
    複数の経路を試して効く経路を採用する:
      1) SetMetadata(dict) — 一括書き込み
      2) SetMetadata(key, value) — 個別書き込み (フォールバック)
    結果は戻り値 dict に集計、verbose=True 時は Console に詳細出力.
    """
    sc = dict(sidecar_dict)
    sc["_summary"] = build_summary(sidecar_dict)
    sc["_look"] = build_look(sidecar_dict)
    sc["_aperture"] = build_aperture(sidecar_dict)
    sc["_stabilization"] = build_stabilization(sidecar_dict)
    sc["_sharpness_ui"] = build_sharpness_ui(sidecar_dict)
    sc["_nr_ui"] = build_nr_ui(sidecar_dict)

    # Camera Notes 欄は過去バージョンで整形済みテキストを書き込んでいたが、
    # Custom 18 項目に集約したため空文字で明示的にクリアする.
    try:
        clip.SetMetadata("Camera Notes", "")
    except Exception:
        pass

    # Firmware: 旧版が MOV の FujiFilm:Version を誤ってファーム ("1.30") として
    # 書き込んでいた. サイドカーに firmware が無い (= MOV にファーム記録なし) ときは、
    # 過去に書き込まれた誤値が DaVinci Resolve 側に残るのを防ぐため明示的にクリアする.
    # (空値は通常スキップされ DaVinci Resolve の旧値が残るため、ここで個別にクリアする)
    if not (sidecar_dict.get("camera", {}) or {}).get("firmware"):
        try:
            clip.SetMetadata("Firmware", "")
        except Exception:
            pass

    # ---- 標準フィールド (個別 SetMetadata) ----
    std_applied = 0
    std_failed = []
    for key, path in STANDARD_FIELD_MAP:
        val = dotted_get(sc, path)
        if val is None or val == "":
            continue
        sval = str(val)
        if key in NUMERIC_BUILTIN_FIELDS and not _is_numeric(sval):
            std_failed.append(f"{key} (non-numeric skipped)")
            continue
        try:
            ok = clip.SetMetadata(key, sval)
            if ok:
                std_applied += 1
            else:
                std_failed.append(key)
        except Exception as e:
            std_failed.append(f"{key} ({e})")

    # ---- Custom フィールド ----
    # dict に集約 → 一括書き込みを試行
    custom_dict = {}
    for key, path in CUSTOM_FIELD_MAP:
        val = dotted_get(sc, path)
        if val is None or val == "":
            continue
        if key in NUMERIC_BUILTIN_FIELDS and not _is_numeric(val):
            continue
        custom_dict[key] = str(val)

    custom_applied = 0
    custom_failed = []
    custom_method = "individual"

    # bulk dict 書き込み (clip.SetMetadata(custom_dict)) は DaVinci Resolve を不安定化させ、
    # 後続クリップの GetClipProperty を巻き込んで native crash する要因のため撤去
    # (2026-06-21 実測)。個別 SetMetadata のみ行う。
    if custom_dict:
        for key, sval in custom_dict.items():
            try:
                ok = clip.SetMetadata(key, sval)
                if ok:
                    custom_applied += 1
                else:
                    custom_failed.append(key)
            except Exception as e:
                custom_failed.append(f"{key} ({e})")

    return {
        "std_applied": std_applied,
        "std_failed": std_failed,
        "custom_applied": custom_applied,
        "custom_failed": custom_failed,
        "custom_method": custom_method,
        "custom_total": len(custom_dict),
    }


# ---------- メイン ----------


def main(resolve=None):
    if resolve is None:
        resolve = get_resolve()
    if resolve is None:
        print("ERROR: DaVinci Resolve オブジェクトが取得できません。DaVinci Resolve Studio から実行してください。")
        return 1

    pm = resolve.GetProjectManager()
    project = pm.GetCurrentProject() if pm else None
    if project is None:
        print("ERROR: アクティブなプロジェクトがありません。")
        return 1

    mp = project.GetMediaPool()
    folder = mp.GetCurrentFolder()
    clips = collect_all_clips_recursive(folder)

    mode = "UI 補正あり (+4)" if APPLY_UI_OFFSET else "メタデータ生値 (補正なし)"
    print(f"=== Import Sidecar Generator ===")
    print(f"  script: {SCRIPT_NAME} v{SCRIPT_VERSION} ({SCRIPT_REV_DATE})")
    print(f"Sharpness / Noise Reduction: {mode}")
    print(f"Current bin: {folder.GetName()}")
    print(f"Clips found (recursive): {len(clips)}")

    total = 0
    matched = 0
    success = 0
    skip = 0
    std_total = 0
    custom_total_written = 0
    custom_total_attempted = 0
    methods_seen = {}
    failed_custom_keys = {}
    for clip in clips:
        total += 1
        clip_props = clip.GetClipProperty() or {}
        file_path = clip_props.get("File Path", "")
        if not file_path:
            skip += 1
            continue
        sidecar = find_sidecar(file_path)
        if sidecar is None:
            skip += 1
            continue
        try:
            with open(sidecar, "r", encoding="utf-8") as f:
                data = json.load(f)
            res = apply_metadata(clip, data, verbose=True)
            matched += 1
            std_total += res["std_applied"]
            custom_total_written += res["custom_applied"]
            custom_total_attempted += res["custom_total"]
            if res["custom_method"]:
                methods_seen[res["custom_method"]] = methods_seen.get(res["custom_method"], 0) + 1
            for k in res["custom_failed"]:
                failed_custom_keys[k] = failed_custom_keys.get(k, 0) + 1
            if res["std_applied"] > 0 or res["custom_applied"] > 0:
                success += 1
                clip_name = clip_props.get("Clip Name", os.path.basename(file_path))
                print(f"  ✔ {clip_name}  (std {res['std_applied']} / custom {res['custom_applied']}/{res['custom_total']} via {res['custom_method']})")
        except Exception as e:
            print(f"  ✘ {os.path.basename(file_path)}: {e}")

    print()
    print(f"Result: {success}/{matched} clips updated (sidecar matched), "
          f"{total - matched} without sidecar")
    print(f"  Standard fields written : {std_total}")
    print(f"  Custom   fields written : {custom_total_written} / {custom_total_attempted} attempted")
    if methods_seen:
        print(f"  Custom write method     : {methods_seen}")
    if failed_custom_keys:
        print(f"  Custom write FAILED keys (DaVinci Resolve に登録されていない可能性):")
        for k, n in sorted(failed_custom_keys.items(), key=lambda x: -x[1]):
            print(f"    {k}  ({n} clips)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
