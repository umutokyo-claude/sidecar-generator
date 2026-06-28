#!/usr/bin/env python3
"""Sidecar Generator — PySide6 GUI エントリ."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtCore import (
    QObject,
    QRunnable,
    QSize,
    Qt,
    QThreadPool,
    QTimer,
    Signal,
    Slot,
)
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPalette, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QStatusBar,
    QStyleFactory,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from sidecar_generator import __tool_name__, __version__
from sidecar_generator.extractor import SUPPORTED_EXTENSIONS, extract
from sidecar_generator.sidecar_writer import sidecar_path_for, write

FUJIFILM_GREEN = "#0FA03E"
FUJIFILM_GREEN_HOVER = "#1FB44E"
BG = "#1c1c1e"
PANEL = "#2c2c2e"
PANEL2 = "#3a3a3c"
FOLDER_BTN_BG = "#2c2c2e"
FOLDER_BTN_HOVER = "#3a3a3c"
TEXT = "#f5f5f7"
DIM = "#98989d"
BORDER = "#0d0d0e"

QSS = f"""
QMainWindow, QWidget {{ background: {BG}; color: {TEXT}; }}
QStatusBar {{ background: #252527; color: {DIM}; border-top: 1px solid {BORDER}; }}
QLineEdit {{
    background: {BG}; color: {DIM};
    border: 1px solid {BORDER}; border-radius: 4px;
    padding: 5px 10px; font-family: -apple-system, "Hiragino Sans", "Helvetica Neue", sans-serif; font-size: 11px;
    selection-background-color: transparent;
    selection-color: {DIM};
}}
QPushButton {{
    background: {PANEL2}; color: {TEXT};
    border: none; border-radius: 5px;
    padding: 6px 14px; font-size: 12px;
}}
QPushButton:hover {{ background: #4a4a4c; }}
QTableWidget {{
    background: {BG}; color: {TEXT};
    gridline-color: transparent;
    border: none;
    font-size: 12px;
    outline: 0;
}}
QTableWidget::item {{ padding: 0px 20px; background: transparent; }}
QTableWidget::item:selected {{ background: transparent; color: {TEXT}; }}
QTableWidget::item:hover {{ background: transparent; }}
/* ヘッダー section の水平 padding は section の幅を圧迫するため 0 にする.
   Clip Name 列は first / Status 列は last で個別に padding を指定. */
QHeaderView::section {{
    background: #252527; color: {DIM};
    padding: 10px 0; border: none;
    border-bottom: 1px solid {BORDER};
    font-size: 11px; font-weight: 500;
}}
QHeaderView::section:first {{ padding-left: 20px; }}
QHeaderView::section:last {{ padding-right: 0; }}
QTableCornerButton::section {{
    background: #252527; border: none;
    border-bottom: 1px solid {BORDER};
}}
QProgressBar {{
    background: {BORDER}; border: none; border-radius: 3px;
    text-align: center; color: transparent;
    max-height: 6px;
}}
QProgressBar::chunk {{ background: {FUJIFILM_GREEN}; border-radius: 3px; }}
QLabel#statusLabel {{ color: {DIM}; font-size: 11px; }}

QScrollBar:vertical {{
    background: {BG}; width: 8px; margin: 0; border: none;
}}
QScrollBar::handle:vertical {{
    background: #3a3a3c; border-radius: 4px; min-height: 24px;
}}
QScrollBar::handle:vertical:hover {{ background: #4a4a4c; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0; background: transparent; border: none;
}}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
}}
QScrollBar:horizontal {{
    background: {BG}; height: 8px; margin: 0; border: none;
}}
QScrollBar::handle:horizontal {{
    background: #3a3a3c; border-radius: 4px; min-width: 24px;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0; background: transparent; border: none;
}}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    background: transparent;
}}
"""


def make_folder_outline_icon(size: int = 22, stroke: str = "#98989d") -> QIcon:
    """フォルダ形のアウトラインアイコン (SF Symbols 風、塗りなし).

    Retina ディスプレイで滲まないよう、物理ピクセル 2 倍で描画して
    setDevicePixelRatio(2) を設定する.
    """
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication

    dpr = 2
    app = QGuiApplication.instance()
    if app is not None:
        screen = app.primaryScreen()
        if screen is not None:
            dpr = max(2, int(round(screen.devicePixelRatio())))
    pm = QPixmap(size * dpr, size * dpr)
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    pen = QPen(QColor(stroke))
    # mockup SVG (stroke-width 1 on 24×24 viewBox @ 22px) より気持ち太め
    pen.setWidthF(1.4)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    # DPR 設定済なので論理座標 = size. ベース viewBox 24x24.
    s = size / 24
    path = QPainterPath()
    path.moveTo(3 * s, 8 * s)
    path.quadTo(3 * s, 6.5 * s, 4.5 * s, 6.5 * s)
    path.lineTo(8.5 * s, 6.5 * s)
    path.quadTo(9.3 * s, 6.5 * s, 9.8 * s, 7 * s)
    path.lineTo(10.7 * s, 8 * s)
    path.quadTo(11 * s, 8.3 * s, 11.5 * s, 8.3 * s)
    path.lineTo(19.5 * s, 8.3 * s)
    path.quadTo(21 * s, 8.3 * s, 21 * s, 9.8 * s)
    path.lineTo(21 * s, 17.5 * s)
    path.quadTo(21 * s, 19 * s, 19.5 * s, 19 * s)
    path.lineTo(4.5 * s, 19 * s)
    path.quadTo(3 * s, 19 * s, 3 * s, 17.5 * s)
    path.closeSubpath()
    p.drawPath(path)
    p.end()
    return QIcon(pm)


def make_check_circle_pixmap(size: int = 28, fill: str = "#00873E") -> QPixmap:
    """緑丸の中に白いチェックマークを描いた pixmap (retina 対応)."""
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QGuiApplication

    dpr = 2
    app = QGuiApplication.instance()
    if app is not None:
        screen = app.primaryScreen()
        if screen is not None:
            dpr = max(2, int(round(screen.devicePixelRatio())))
    pm = QPixmap(size * dpr, size * dpr)
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    # 緑丸 (pixmap の 100% フィル)
    p.setBrush(QColor(fill))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(0, 0, size, size)
    # 白チェック (mockup の 28 viewBox 8,14 → 12,18 → 20,10 を踏襲)
    pen = QPen(QColor("white"))
    pen.setWidthF(size / 11)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    s = size / 28
    p.drawLine(QPointF(8 * s, 14 * s), QPointF(12 * s, 18 * s))
    p.drawLine(QPointF(12 * s, 18 * s), QPointF(20 * s, 10 * s))
    p.end()
    return pm


class CompletionToast(QDialog):
    """完了通知用の小さなフレームレスダイアログ.

    緑丸チェック + Completed テキスト. 3 秒で自動消滅、クリックでも閉じる.
    """

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(160, 48)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        panel = QFrame()
        panel.setStyleSheet(
            "QFrame { background: #2c2c2e; border-radius: 10px; }"
        )
        outer.addWidget(panel)

        layout = QHBoxLayout(panel)
        layout.setContentsMargins(14, 8, 14, 8)
        layout.setSpacing(8)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        icon = QLabel()
        icon.setPixmap(make_check_circle_pixmap(20, FUJIFILM_GREEN))
        icon.setFixedSize(20, 20)
        layout.addWidget(icon)

        text = QLabel("Completed")
        text.setStyleSheet(f"color: {TEXT}; font-size: 13px; font-weight: 500;")
        layout.addWidget(text)

        # 3 秒後に自動消滅
        QTimer.singleShot(3000, self.close)

    def mousePressEvent(self, event) -> None:  # noqa: D401
        """どこをクリックしても閉じる."""
        self.close()
        super().mousePressEvent(event)


class WorkerSignals(QObject):
    started = Signal(int)  # row
    finished = Signal(int, bool, str)  # row, ok, message


class ExtractTask(QRunnable):
    def __init__(self, row: int, src: Path) -> None:
        super().__init__()
        self.row = row
        self.src = src
        self.signals = WorkerSignals()

    @Slot()
    def run(self) -> None:
        self.signals.started.emit(self.row)
        try:
            sidecar = extract(self.src)
            write(sidecar, sidecar_path_for(self.src))
            self.signals.finished.emit(self.row, True, "")
        except Exception as e:  # noqa: BLE001
            # 失敗時はホームの Logs にトレースを残す (frozen .app 時のデバッグ用).
            import traceback
            log_dir = Path.home() / "Library" / "Logs" / "Sidecar Generator"
            try:
                log_dir.mkdir(parents=True, exist_ok=True)
                with (log_dir / "extract_errors.log").open("a") as fh:
                    fh.write(f"--- {self.src} ---\n")
                    fh.write(traceback.format_exc())
                    fh.write("\n")
            except Exception:
                pass
            self.signals.finished.emit(self.row, False, str(e))


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"{__tool_name__}  v{__version__}")
        self.resize(560, 480)
        self.setMinimumSize(QSize(480, 360))
        self.targets: list[Path] = []
        self.thread_pool = QThreadPool.globalInstance()
        self.thread_pool.setMaxThreadCount(3)
        self.completed_count: int = 0

        self._build_ui()

    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # --- Toolbar ---
        toolbar = QWidget()
        toolbar.setStyleSheet(f"background: #252527; border-bottom: 1px solid {BORDER};")
        tb = QHBoxLayout(toolbar)
        tb.setContentsMargins(20, 16, 20, 16)
        tb.setSpacing(10)
        self.folder_btn = QPushButton()
        self.folder_btn.setIcon(make_folder_outline_icon(22))
        self.folder_btn.setIconSize(QSize(22, 22))
        # Clip Name (テーブルセル left padding 20px) と左端を揃えるため
        # folder_btn の幅 = アイコン幅、padding 0 で左寄せにする.
        self.folder_btn.setFixedSize(QSize(22, 22))
        self.folder_btn.setStyleSheet(
            "QPushButton { background: transparent; border: none; padding: 0; }"
            "QPushButton:hover { background: rgba(255,255,255,0.05); border-radius: 4px; }"
        )
        self.folder_btn.setToolTip("フォルダを選択")
        self.folder_btn.clicked.connect(self._choose_folder)
        self.path_edit = QLineEdit()
        self.path_edit.setReadOnly(True)
        self.path_edit.setPlaceholderText("MXF / MOV / JPEG を含むフォルダを選択")
        # フォーカスを受け取らせない (focusIn の selectAll を抑止)
        self.path_edit.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        # macOS の Fusion 下では QPalette.Base が滲んで QSS の background が
        # 上書きされて見えるケースがあるため、per-widget の stylesheet で
        # path 専用の濃いめのダーク (#131315) を直接適用する.
        self.path_edit.setStyleSheet(
            f"""
            QLineEdit {{
                background-color: #131315;
                color: {DIM};
                border: 1px solid {BORDER};
                border-radius: 4px;
                padding: 5px 10px;
                font-family: -apple-system, "Hiragino Sans", "Helvetica Neue", sans-serif;
                font-size: 11px;
                selection-background-color: transparent;
                selection-color: {DIM};
            }}
            """
        )
        self.gen_btn = QPushButton("Generate")
        # macOS Fusion style 下では QSS の #primary セレクタが効きにくいケースが
        # あるため、per-widget の stylesheet で確実に FUJIFILM グリーンを適用する.
        self.gen_btn.setStyleSheet(
            f"""
            QPushButton {{
                background-color: {FUJIFILM_GREEN};
                color: white;
                border: none;
                border-radius: 5px;
                padding: 6px 14px;
                font-size: 12px;
            }}
            QPushButton:hover {{ background-color: {FUJIFILM_GREEN_HOVER}; }}
            QPushButton:disabled {{ background-color: #3a3a3c; color: {DIM}; }}
            """
        )
        self.gen_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.gen_btn.setEnabled(False)
        self.gen_btn.clicked.connect(self._on_generate)
        tb.addWidget(self.folder_btn)
        tb.addWidget(self.path_edit, 1)
        tb.addWidget(self.gen_btn)
        root.addWidget(toolbar)

        # --- Custom Header (QHeaderView は使わず、上下 8px ブリージングを
        #     正確に制御するため自前の QWidget で組む) ---
        header_widget = QWidget()
        header_widget.setFixedHeight(35)
        header_widget.setStyleSheet(
            f"QWidget {{ background: #252527; border-bottom: 1px solid {BORDER}; }}"
        )
        hl = QHBoxLayout(header_widget)
        hl.setContentsMargins(20, 0, 0, 0)  # mockup .header padding 10 20 (上下は固定高で吸収)
        hl.setSpacing(0)
        clip_header_label = QLabel("Clip Name")
        clip_header_label.setStyleSheet(
            f"background: transparent; color: {DIM}; font-size: 11px; font-weight: 500;"
        )
        hl.addWidget(clip_header_label, 1)
        status_header_label = QLabel("Status")
        status_header_label.setStyleSheet(
            f"background: transparent; color: {DIM}; font-size: 11px; font-weight: 500;"
        )
        status_header_label.setFixedWidth(64)
        status_header_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hl.addWidget(status_header_label)
        root.addWidget(header_widget)

        # --- 8px 上ブリージング (mockup .tbl padding-top: 8px) ---
        top_spacer = QWidget()
        top_spacer.setFixedHeight(8)
        top_spacer.setStyleSheet(f"background: {BG};")
        root.addWidget(top_spacer)

        # --- Table ---
        self.table = QTableWidget()
        self.table.setColumnCount(2)
        h = self.table.horizontalHeader()
        h.setVisible(False)  # 自前ヘッダーを使うので非表示
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(1, 64)  # mockup 準拠
        self.table.verticalHeader().setVisible(False)
        # 行高 24px (mockup 準拠) を固定で設定
        v = self.table.verticalHeader()
        v.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        v.setDefaultSectionSize(24)
        v.setMinimumSectionSize(24)
        self.table.setShowGrid(False)
        self.table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.setMouseTracking(False)
        self.table.setFrameShape(QFrame.Shape.NoFrame)
        root.addWidget(self.table, 1)

        # --- 8px 下ブリージング (mockup .tbl padding-bottom: 8px) ---
        bottom_spacer = QWidget()
        bottom_spacer.setFixedHeight(8)
        bottom_spacer.setStyleSheet(f"background: {BG};")
        root.addWidget(bottom_spacer)

        # --- Footer ---
        footer = QWidget()
        footer.setStyleSheet(f"background: #252527; border-top: 1px solid {BORDER};")
        ft = QHBoxLayout(footer)
        ft.setContentsMargins(20, 14, 20, 14)
        ft.setSpacing(14)
        self.status_label = QLabel("0 / 0 clips processed")
        self.status_label.setObjectName("statusLabel")
        self.progress = QProgressBar()
        self.progress.setMaximum(100)
        # mockup どおり、status_label の右側で残り幅いっぱい (flex:1) に伸ばす
        ft.addWidget(self.status_label)
        ft.addWidget(self.progress, 1)
        root.addWidget(footer)

    # ---------- Actions ----------

    def _choose_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "MXF/MOV/JPEG を含むフォルダを選択")
        if folder:
            self._load_folder(Path(folder))

    def _load_folder(self, folder: Path) -> None:
        self.path_edit.setText(str(folder))
        # 拡張子大文字小文字両方を拾う
        targets: list[Path] = []
        for ext in SUPPORTED_EXTENSIONS:
            targets.extend(folder.rglob(f"*{ext}"))
            targets.extend(folder.rglob(f"*{ext.upper()}"))
        # 重複削除 + ソート
        seen: set[Path] = set()
        dedup: list[Path] = []
        for p in sorted(targets):
            if p not in seen:
                seen.add(p)
                dedup.append(p)
        self.targets = dedup
        self._populate_table()
        self.gen_btn.setEnabled(len(self.targets) > 0)
        self.status_label.setText(f"0 / {len(self.targets)} clips processed")
        self.status_label.setStyleSheet("")  # 完了状態の緑をリセット
        self.progress.setValue(0)

    def _populate_table(self) -> None:
        # mockup の ✔︎ サイズに揃えるため、Status 列だけフォントを 16px に拡大.
        # (Clip Name はテーブル既定の 12px で OK)
        status_font = QFont(self.table.font())
        status_font.setPixelSize(16)
        self.table.setRowCount(len(self.targets))
        for i, p in enumerate(self.targets):
            self.table.setItem(i, 0, QTableWidgetItem(p.name))
            status_item = QTableWidgetItem("")
            status_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            status_item.setFont(status_font)
            self.table.setItem(i, 1, status_item)

    def _on_generate(self) -> None:
        if not self.targets:
            return
        self.gen_btn.setEnabled(False)
        self.folder_btn.setEnabled(False)
        self.completed_count = 0
        for i, src in enumerate(self.targets):
            task = ExtractTask(i, src)
            task.signals.started.connect(self._on_task_started)
            task.signals.finished.connect(self._on_task_finished)
            self.thread_pool.start(task)

    @Slot(int)
    def _on_task_started(self, row: int) -> None:
        item = self.table.item(row, 1)
        if item:
            item.setText("…")
            item.setForeground(Qt.GlobalColor.gray)

    @Slot(int, bool, str)
    def _on_task_finished(self, row: int, ok: bool, message: str) -> None:
        item = self.table.item(row, 1)
        if item:
            if ok:
                item.setText("✔︎")
                from PySide6.QtGui import QColor
                item.setForeground(QColor(FUJIFILM_GREEN))
            else:
                item.setText("✘")
                item.setForeground(Qt.GlobalColor.red)
                item.setToolTip(message)
        self.completed_count += 1
        total = len(self.targets)
        self.progress.setValue(int(self.completed_count / total * 100))
        if self.completed_count >= total:
            self.status_label.setText(f"✔︎  Completed  ({total} clips)")
            self.status_label.setStyleSheet(
                f"color: {FUJIFILM_GREEN}; font-size: 12px; font-weight: 500;"
            )
            self.gen_btn.setEnabled(True)
            self.folder_btn.setEnabled(True)
            toast = CompletionToast(self)
            # メインウィンドウの中央に配置
            geo = self.geometry()
            toast.move(
                geo.center().x() - toast.width() // 2,
                geo.center().y() - toast.height() // 2,
            )
            toast.show()
        else:
            self.status_label.setText(f"{self.completed_count} / {total} clips processed")


def _ensure_utf8_locale() -> None:
    """.app を Finder から起動すると LANG/LC_ALL が未設定で subprocess の
    mediainfo 等が日本語パスを壊す. UTF-8 ロケールを既定で入れておく.
    """
    os.environ.setdefault("LANG", "en_US.UTF-8")
    os.environ.setdefault("LC_ALL", "en_US.UTF-8")


def _diag_mode() -> int:
    """環境変数 SIDECAR_DIAG_FILE が指す素材 1 件を抽出してログだけ書いて終了する.

    .app 内 Python と subprocess 環境の検証用. UI を起動せず即終了する.
    """
    import traceback
    target = os.environ.get("SIDECAR_DIAG_FILE")
    if not target:
        return -1  # noop
    log_dir = Path.home() / "Library" / "Logs" / "Sidecar Generator"
    log_dir.mkdir(parents=True, exist_ok=True)
    log = log_dir / "diag.log"
    with log.open("w") as fh:
        fh.write(f"sys.executable = {sys.executable}\n")
        fh.write(f"sys.frozen     = {getattr(sys, 'frozen', False)}\n")
        fh.write(f"sys._MEIPASS   = {getattr(sys, '_MEIPASS', None)}\n")
        fh.write(f"PATH           = {os.environ.get('PATH')}\n")
        from sidecar_generator import binaries
        for t in ("exiftool", "ffprobe", "mediainfo"):
            fh.write(f"{t} -> {binaries.resolve(t)}\n")
        try:
            from sidecar_generator.extractor import extract
            s = extract(Path(target))
            fh.write(f"\nOK: camera={s.camera.make} {s.camera.model} firmware={s.camera.firmware}\n")
        except Exception:
            fh.write("\nFAIL:\n")
            fh.write(traceback.format_exc())
    return 0


def main() -> int:
    _ensure_utf8_locale()
    if os.environ.get("SIDECAR_DIAG_FILE"):
        return _diag_mode()
    app = QApplication(sys.argv)
    app.setApplicationName(__tool_name__)
    app.setStyle(QStyleFactory.create("Fusion"))
    # Force dark palette
    pal = QPalette()
    from PySide6.QtGui import QColor
    pal.setColor(QPalette.ColorRole.Window, QColor(BG))
    pal.setColor(QPalette.ColorRole.WindowText, QColor(TEXT))
    pal.setColor(QPalette.ColorRole.Base, QColor(BG))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor(PANEL))
    pal.setColor(QPalette.ColorRole.Text, QColor(TEXT))
    pal.setColor(QPalette.ColorRole.Button, QColor(PANEL2))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor(TEXT))
    pal.setColor(QPalette.ColorRole.Highlight, QColor(FUJIFILM_GREEN))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor("white"))
    app.setPalette(pal)
    app.setStyleSheet(QSS)
    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
