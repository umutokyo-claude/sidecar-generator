# Sidecar Generator

撮影クリップからメタデータを抽出し、JSON サイドカーファイルとして書き出して DaVinci Resolve のメタデータパネルから閲覧可能にするツール。

対応機種: FUJIFILM GFX Series
動作確認済み: GFX ETERNA 55 / GFX100 II

## できること

- 撮影クリップ (`.MXF` / `.MOV` 等) から、メーカー独自フィールドを含むメタデータを抽出
- 抽出結果を統一スキーマの JSON サイドカーファイル (`<clip>.<ext>.json`) として出力
- DaVinci Resolve Studio で同梱の Workspace Script を実行し、選択中の Bin のクリップへ標準メタデータ + カスタムフィールドを反映

対応機種はパーサを追加して拡張可能。
色補正の自動適用は本ツールの責務外で、あくまでメタデータ閲覧用。

## おもな対応メタデータ

- Camera: Make / Model / Firmware Version / Internal Serial Number
- Exposure: Exposure Mode / ISO / Aperture (F-number / T-stop) / Shutter Speed / Shutter Angle / Exposure Compensation / Metering Mode / Neutral Density Filter
- White Balance: Mode / Auto White Balance Mode / Color Temperature (Kelvin)
- FUJIFILM Image Development: Film Simulation (Eterna / Provia / Velvia / ACROS / Classic Chrome / ...) / Highlight Tone / Shadow Tone / Sharpness / Saturation / Noise Reduction / Grain Effect / Image Quality
- Shooting Mode: Picture Mode / Focus Mode / Auto Bracketing / Video Recording Mode
- Focus: Autofocus Area Setting / Focus Distance / Focus Warning / Blur Warning
- Lens: Make / Model / Focal Length Range / Actual Focal Length / Maximum Aperture / Peripheral Illumination Correction / Electrical Extender
- Image Stabilization: Optical (OIS) / In-Body (IBIS) / Digital (DIS)
- Sensor: Readout Mode / Capture Frame Rate
- Timecode: First Frame / Last Frame
- Video: Codec / Resolution / Bit Depth / Gamut / Matrix Coefficients / Transfer Characteristic (SMPTE Universal Label)

## 動作要件

- OS: macOS 12.0 以降（Win非対応）
- DaVinci Resolve Studio
- 使用ツール: Python 3.10+ / PySide6 / exiftool / ffprobe / mediainfo（.app 版にすべて同梱済み）

## 使い方

1. Sidecar Generator を起動する（`Sidecar Generator.app` をダブルクリック）
2. 📁 アイコンから、読み込みたい撮影クリップを含むフォルダを選択する
3. Generate ボタンを押す
4. 各クリップの行に ✔︎ が付けば完了
5. 各クリップと同じフォルダに、JSON サイドカーファイルが生成される（元クリップ名 + `.json`。例: `A001_0101.MXF` → `A001_0101.MXF.json`）

### DaVinci Resolve に取り込む

1. `resolve_scripts/` の import スクリプトを以下にコピー (初回のみ。両方同梱):
   - `import Sidecar Files.py` … 標準版（GFX ETERNA 55 の Sharpness / Noise Reduction をカメラ UI 表示値に補正）
   - `import original Sidecar Files.py` … 無補正版（Sharpness / Noise Reduction 値の補正なし）

   ```
   ~/Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Edit/
   ```

2. DaVinci Resolve Studio でプロジェクトを開き、メディアプールに対象クリップを取り込む
3. `Workspace > Scripts > Edit > import Sidecar Files` を実行
4. Console に「✔ <clip>  (N fields written)」が並び、各クリップの Inspector > Metadata に撮影時パラメータが反映される

Sidecar Generator は、DaVinci Resolve の以下 18 個のカスタムフィールドへ書き込みます。
値はすべて文字列で書き込むため、各フィールドの Field Type は **Text Input** にしてください。

### カスタムフィールドの登録手順

1. DaVinci Resolve Studio で Project Settings → Metadata → Custom Metadata を開く
2. 新しいフィールドを追加する
3. 下表の Field Name を**完全一致**で入力し、Field Type は **Text Input** にする
4. 18 個すべてを登録して保存する

- Camera Model
- Camera Serial
- Firmware
- Recording Format
- ISO Sensitivity
- Aperture
- Shutter
- Internal ND
- Color Temperature
- Look
- Sharpness
- Noise Reduction
- Lens Model
- Focal Length
- Focus Position
- AF Area Setting
- Image Stabilization
- Peripheral Lighting

## ファイル構成

```
sidecar-generator/
  README.md                      ← このファイル
  requirements.txt               ← PySide6
  build.sh                       ← .app バンドルビルドスクリプト
  sidecar_generator.spec               ← PyInstaller spec
  gui.py                         ← GUI エントリ
  sidecar_generator/
    __init__.py
    binaries.py                  ← 同梱バイナリのパス解決
    extractor.py                 ← 拡張子振り分け
    mxf_parser.py                ← MXF + FUJIFILM Private DM (MVTG) 解析
    mov_parser.py                ← MOV + ExifTool 経由 (GFX100 II 等)
    schema.py                    ← 統一サイドカースキーマ
    sidecar_writer.py            ← JSON 書き出し
  resolve_scripts/
    import Sidecar Files.py          ← DaVinci Resolve Workspace Script (UI 補正あり)
    import original Sidecar Files.py ← 同 (補正なし)
  scripts/
    fetch_vendor.sh              ← 同梱バイナリを配布元から取得 (build.sh から呼ばれる)
  vendor/                        ← 同梱用 CLI バイナリ (ビルド時取得、リポジトリ非同梱)
    README.md                    ← 取得元 URL とバージョン
  Resources/
    AppIcon.icns                 ← .app アイコン (build.sh が生成)
```

## .app ビルド手順

1. Python.framework 3.10 (python.org 公式インストーラ、`/Library/Frameworks/Python.framework/Versions/3.10/`) と Xcode Command Line Tools (`codesign`) を用意する
2. `./build.sh` を実行する。exiftool / ffprobe / mediainfo は再配布制約 (GPL / Artistic 等) を避けるためリポジトリに含めず、`scripts/fetch_vendor.sh` 経由で各配布元から自動取得される (取得元・バージョン・SHA-256 は `vendor/README.md`)
3. 生成された `dist/Sidecar Generator.app` を `/Applications/` にコピーする。ad-hoc 署名のため初回起動時に Gatekeeper 警告が出るが「開く」を選べば以降は許可される

## 注意事項

- Transfer Characteristic UL `0E24010101010000` は FUJIFILM 独自の Private 識別子で公式仕様は非公開。本ツールでは「FUJIFILM Private (F-Log2 推定)」のヒント文字列のみ記録する。DaVinci Resolve 側で Input Color Space は手動で `Fujifilm F-Log2` / `Fujifilm F-Log2 C` 等 (DaVinci Resolve のメニュー表記) を選ぶ必要がある (DaVinci Resolve 20.3.2 以降)
- カメラ内で PeripheralLighting が `On` だった場合、ProRes には既に周辺光量補正済みの画が記録されている (情報として記録するのみ、DaVinci Resolve 側での扱いは別判断)
- GFX100 II の `.MOV` 抽出経路は機内記録 (QuickTime) の FUJIFILM MakerNote を対象とする
- 対応形式は機内記録の `.MXF` / `.MOV` に加え、Atomos 外部収録の ProRes RAW (`.MOV`) と ETERNA の JPEG 静止画 (`.JPG`) にも対応する
- 自己完結型 `.app` は `./build.sh` で生成できる

## バージョン

- v1.0.0 — 初版公開（対応機種: FUJIFILM GFX Series）

## ライセンス

- 本体: MIT License (`LICENSE`)
- 同梱する第三者 CLI ツール (exiftool / ffprobe / mediainfo) はそれぞれ独自ライセンス。詳細は `NOTICE` を参照。これらはソースには含めず、ビルド時に各配布元から取得する。
