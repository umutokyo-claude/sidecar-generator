# vendor/ — 同梱バイナリ

Sidecar Generator の .app バンドルに同梱する自己完結型 CLI ツール群。
PyInstaller spec から `Contents/Resources/bin/` 配下に配置される。

## 配置構成

```
vendor/
  exiftool/
    exiftool          ExifTool 本体（Perl スクリプト, /usr/bin/env perl 経由実行）
    lib/              ExifTool 同梱 Perl モジュール群
  ffprobe             ffprobe 単独実行バイナリ（arm64 native, static link）
  mediainfo/
    mediainfo         MediaInfo CLI 単独実行バイナリ（universal binary）
```

## バージョンと取得元

| Tool       | Version    | Arch        | Source                                                                    |
| ---------- | ---------- | ----------- | ------------------------------------------------------------------------- |
| ExifTool   | 13.58      | (any Perl)  | https://github.com/exiftool/exiftool/archive/refs/tags/13.58.tar.gz       |
| ffprobe    | 7.1        | arm64       | https://www.osxexperts.net/ffprobe71arm.zip                               |
| mediainfo  | 26.05      | universal   | https://mediaarea.net/download/binary/mediainfo/26.05/MediaInfo_CLI_26.05_Mac.dmg |

ExifTool は exiftool.org が旧版を残さないため、永続する GitHub タグ tarball を取得元とする。

## SHA-256（ダウンロード成果物）

`scripts/fetch_vendor.sh` が取得直後に照合する。値はこの表と一致させること。

```
exiftool 13.58 (tar.gz)        34f8e52f5b11806eba1174601bf38801508d4f05f3fef2265b3ce8e1079007b5
ffprobe 7.1 (zip)              156a2c4da546e7d86877dd204df026eeda79aee8a80af8f04cd00f9b02687aa0
MediaInfo 26.05 (dmg)          507605a7c8f1054a6996d99a4ef5b5a0711cfbf2f8ca2ef5161d6ee701ea8015
```

## 再ステージング手順

更新時は同 URL から取得して以下に展開:

```
# ExifTool (GitHub タグ tarball)
tar xzf exiftool-X.XX.tar.gz
cp exiftool-X.XX/exiftool vendor/exiftool/exiftool
cp -R exiftool-X.XX/lib   vendor/exiftool/lib

# ffprobe
unzip ffprobeXXarm.zip -d ./tmp
cp tmp/ffprobe vendor/ffprobe
chmod +x vendor/ffprobe

# MediaInfo
hdiutil attach MediaInfo_CLI_XX.XX_Mac.dmg
xar -xf /Volumes/MediaInfo/mediainfo.pkg
gzcat Payload | cpio -i
cp usr/local/bin/mediainfo vendor/mediainfo/mediainfo
chmod +x vendor/mediainfo/mediainfo
hdiutil detach /Volumes/MediaInfo
```

## ライセンス

- ExifTool: Artistic License / GNU GPL
- ffmpeg (ffprobe): GPL v3（osxexperts ビルドは GPL 構成）
- MediaInfo: BSD 2-Clause

これらのバイナリ実体は本リポジトリにはコミットしない（`.gitignore` 済）。
ビルド時に `scripts/fetch_vendor.sh` が上記の配布元から取得し、各ツールは
それぞれのライセンス下で利用される（リポジトリ全体のライセンス表記は `../NOTICE` を参照）。
