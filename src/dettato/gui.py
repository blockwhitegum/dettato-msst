"""Local desktop interface for the dettato transcription pipeline."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from PyQt6.QtCore import QElapsedTimer, QThread, QTimer, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QFont
from PyQt6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QMessageBox, QProgressBar, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from .audio import EXTENSIONS
from .cli import gather, write_outputs

STAGES = {
    "audio": "读取音频",
    "separate_instruments": "MSST 乐器分离",
    "separate_vocals": "MSST 主唱与和声分离",
    "write_stems": "写入 WAV 分轨",
    "load_dettato": "加载 Dettato 模型",
    "tuning": "检测音准",
    "pitched": "识别音符",
    "repair": "修正音符",
    "grouping": "分配乐器轨",
    "drums": "识别鼓点",
    "export": "写入 MIDI 和 JSON",
}
STEM_NAMES = {
    "bass": "贝斯",
    "guitar": "吉他",
    "piano": "钢琴",
    "other": "其他乐器",
    "lead_vocals": "主唱",
    "backing_vocals": "和声",
}
MODES = {
    "direct": ("直接转录 MIDI", "开始转录"),
    "separate": ("MSST 乐器分离 · WAV", "开始分离"),
    "combined": ("MSST 乐器分离后转录", "分离并转录"),
}
STYLE = """
QWidget#window { background: #151929; color: #eef3ff; }
QLabel { color: #e9eefc; }
QLabel#title { font-size: 32px; font-weight: 700; }
QLabel#heading { font-size: 15px; font-weight: 700; }
QLabel#muted { color: #a5b4cd; }
QLabel#status { color: #dbe9ff; font-weight: 600; }
QFrame#drop { background: #1a2741; border: 1px dashed #6887b7; border-radius: 10px; }
QFrame#drop[active="true"] { background: #24395d; border: 1px solid #79adff; }
QFrame#panel { background: #1d2337; border: 1px solid #303c57; border-radius: 10px; }
QPushButton, QComboBox, QLineEdit {
    background: #263451; border: 1px solid #435576; border-radius: 6px;
    color: #edf3ff; padding: 5px 12px; min-height: 23px;
}
QPushButton:hover { background: #33486d; border-color: #80adf8; }
QPushButton#primary { background: #79adff; color: #101d34; border-color: #79adff; font-weight: 700; }
QPushButton#primary:hover { background: #a2c6ff; }
QPushButton:disabled, QPushButton#primary:disabled, QComboBox:disabled, QLineEdit:disabled {
    background: #232b40; color: #8e9cb5; border-color: #363f55;
}
QPushButton:focus, QComboBox:focus, QLineEdit:focus { border-color: #b0ceff; }
QLineEdit { background: #161e32; }
QComboBox { min-width: 90px; }
QComboBox QAbstractItemView {
    background: #202c46; color: #edf3ff; selection-background-color: #385d91;
}
QTableWidget {
    background: #192135; alternate-background-color: #1e2940; color: #e9eefc;
    border: 1px solid #303c57; border-radius: 8px; selection-background-color: #335581;
    padding: 1px;
}
QTableWidget::item { padding: 4px 9px; }
QHeaderView::section {
    background: #242e46; color: #b9c9e2; padding: 7px 9px; border: 0; font-weight: 600;
}
QProgressBar { min-height: 8px; max-height: 8px; background: #101727; border: 0; border-radius: 4px; }
QProgressBar::chunk { background: #79adff; border-radius: 4px; }
QToolTip { background: #222f49; color: #eef3ff; border: 1px solid #50698f; padding: 5px; }
"""


class Cancelled(Exception):
    pass


class Conversion(QThread):
    ready = pyqtSignal(str)
    started_file = pyqtSignal(int)
    progress = pyqtSignal(int, str, int, int)
    result = pyqtSignal(int, str, str)
    load_failed = pyqtSignal(str)
    cancelled_file = pyqtSignal(int)

    def __init__(self, songs, output: Path, device: str | None, parent=None, *, mode="direct"):
        super().__init__(parent)
        self.songs = songs
        self.output = output
        self.device = device
        self.mode = mode

    def check_cancelled(self):
        if self.isInterruptionRequested():
            raise Cancelled

    def run(self):
        try:
            from .pipeline import Dettato, default_device

            self.check_cancelled()
            device = self.device or default_device()
            model = None
            separation = None
            if self.mode == "direct":
                model = Dettato.from_pretrained(device)
            else:
                from .msst import InstrumentSeparation

                separation = InstrumentSeparation(device)
                device = str(separation.device)
        except Cancelled:
            return
        except Exception as error:
            self.load_failed.emit(str(error))
            return

        self.ready.emit(device)
        for row, (relative_name, source) in enumerate(self.songs):
            if self.isInterruptionRequested():
                break
            self.started_file.emit(row)

            def report(stage, done, total):
                self.check_cancelled()
                self.progress.emit(row, stage, done, total)

            try:
                base = self.output / relative_name
                if separation is None:
                    result = model.transcribe(source, progress=report)
                    report("export", 0, 0)
                    candidate = base
                    suffix = 2
                    while Path(f"{candidate}.mid").exists() or Path(f"{candidate}.json").exists():
                        candidate = base.with_name(f"{base.name} ({suffix})")
                        suffix += 1
                    artifact = write_outputs(result, candidate)
                else:
                    from .msst import transcribe_stems, write_stems

                    stems = separation.separate(source, report)
                    report("write_stems", 0, 0)
                    base.parent.mkdir(parents=True, exist_ok=True)
                    with TemporaryDirectory(prefix=".dettato-msst-", dir=base.parent) as temporary:
                        staged = Path(temporary) / "result"
                        staged.mkdir()
                        write_stems(stems, separation.rate, staged)
                        if self.mode == "combined":
                            if model is None:
                                report("load_dettato", 0, 0)
                                model = Dettato.from_pretrained(device)
                            result = transcribe_stems(model, source, stems, separation.rate, report)
                            report("export", 0, 0)
                            midi = write_outputs(result, staged / base.name)
                        self.check_cancelled()
                        target = base.with_name(f"{base.name} - MSST")
                        suffix = 2
                        while target.exists():
                            target = base.with_name(f"{base.name} - MSST ({suffix})")
                            suffix += 1
                        staged.rename(target)
                    artifact = target / midi.name if self.mode == "combined" else target
                    del stems
                self.result.emit(row, str(artifact), "")
            except Cancelled:
                self.cancelled_file.emit(row)
                break
            except Exception as error:
                self.result.emit(row, "", str(error))


def label(text, style=None):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    if style:
        widget.setObjectName(style)
    return widget


def button(text, action, *, primary=False):
    widget = QPushButton(text)
    if primary:
        widget.setObjectName("primary")
    widget.clicked.connect(action)
    return widget


class Window(QWidget):
    def __init__(self, output: Path):
        super().__init__()
        self.setObjectName("window")
        self.setWindowTitle("dettato · 音频转 MIDI")
        self.setMinimumSize(665, 610)
        self.resize(820, 700)
        self.setStyleSheet(STYLE)
        self.setAcceptDrops(True)
        self.songs = []
        self.sources = set()
        self.worker = None
        self.closing = False
        self.stop_requested = False
        self.clock = QElapsedTimer()
        self.timer = QTimer(self)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self.update_elapsed)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 21, 24, 22)
        layout.setSpacing(13)
        header = QVBoxLayout()
        header.setSpacing(2)
        header.addWidget(label("dettato", "title"))
        header.addWidget(label("音频转多轨 MIDI", "muted"))
        layout.addLayout(header)

        self.drop = QFrame()
        self.drop.setObjectName("drop")
        self.drop.setProperty("active", False)
        drop_layout = QVBoxLayout(self.drop)
        drop_layout.setContentsMargins(14, 14, 14, 14)
        drop_layout.setSpacing(7)
        center = Qt.AlignmentFlag.AlignHCenter
        drop_layout.addWidget(label("拖入音频文件或文件夹", "heading"), alignment=center)
        drop_layout.addWidget(label("MP3 · WAV · FLAC · M4A · OGG · AIFF · OPUS", "muted"), alignment=center)
        input_actions = QHBoxLayout()
        input_actions.addStretch()
        self.pick_files = button("选择文件…", self.choose_files)
        self.pick_folder = button("选择文件夹…", self.choose_folder)
        input_actions.addWidget(self.pick_files)
        input_actions.addWidget(self.pick_folder)
        input_actions.addStretch()
        drop_layout.addLayout(input_actions)
        layout.addWidget(self.drop)

        queue_header = QHBoxLayout()
        queue_header.addWidget(label("转录队列", "heading"))
        self.count = label("0 首", "muted")
        queue_header.addWidget(self.count)
        queue_header.addStretch()
        self.remove = button("移除所选", self.remove_selected)
        queue_header.addWidget(self.remove)
        layout.addLayout(queue_header)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["音频文件", "状态", "输出 / 错误"])
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(31)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(1, 90)
        self.table.itemSelectionChanged.connect(self.update_controls)
        layout.addWidget(self.table, 1)

        output_row = QHBoxLayout()
        output_row.addWidget(label("输出目录"))
        self.output = QLineEdit(str(output))
        self.output.setAccessibleName("输出目录")
        self.output.textChanged.connect(self.update_controls)
        output_row.addWidget(self.output, 1)
        self.pick_output = button("更改…", self.choose_output)
        self.open_output = button("打开目录", self.show_output)
        output_row.addWidget(self.pick_output)
        output_row.addWidget(self.open_output)
        layout.addLayout(output_row)

        mode_row = QHBoxLayout()
        mode_row.addWidget(label("处理方式"))
        self.mode = QComboBox()
        self.mode.setAccessibleName("处理方式")
        for value, (title, _) in MODES.items():
            self.mode.addItem(title, value)
        self.mode.currentIndexChanged.connect(self.update_controls)
        mode_row.addWidget(self.mode, 1)
        layout.addLayout(mode_row)

        panel = QFrame()
        panel.setObjectName("panel")
        progress_layout = QVBoxLayout(panel)
        progress_layout.setContentsMargins(13, 11, 13, 13)
        progress_layout.setSpacing(8)
        progress_header = QHBoxLayout()
        self.status = label("等待添加音频", "status")
        progress_header.addWidget(self.status, 1)
        self.elapsed = label("", "muted")
        self.elapsed.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.elapsed.setMinimumWidth(self.elapsed.fontMetrics().horizontalAdvance("已用时 000:00"))
        progress_header.addWidget(self.elapsed)
        progress_layout.addLayout(progress_header)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setAccessibleName("当前阶段进度")
        self.progress.setValue(0)
        progress_layout.addWidget(self.progress)

        action_row = QHBoxLayout()
        action_row.addWidget(label("设备"))
        self.device = QComboBox()
        self.device.setAccessibleName("推理设备")
        self.device.addItem("自动", None)
        self.device.addItem("CUDA", "cuda")
        self.device.addItem("CPU", "cpu")
        action_row.addWidget(self.device)
        self.device_status = label("", "muted")
        self.device_status.setMinimumWidth(self.device_status.fontMetrics().horizontalAdvance("运行于 CUDA:0"))
        action_row.addWidget(self.device_status)
        action_row.addStretch()
        self.stop = button("停止", self.request_stop)
        self.start = button("开始转录", self.start_conversion, primary=True)
        action_row.addWidget(self.stop)
        action_row.addWidget(self.start)
        progress_layout.addLayout(action_row)
        layout.addWidget(panel)
        self.update_controls()

    def update_controls(self):
        running = self.worker is not None
        for widget in (self.pick_files, self.pick_folder, self.output, self.pick_output, self.device, self.mode):
            widget.setEnabled(not running)
        self.remove.setEnabled(not running and bool(self.table.selectedIndexes()))
        self.start.setText(MODES[self.mode.currentData()][1])
        self.start.setEnabled(not running and bool(self.songs) and bool(self.output.text().strip()))
        self.stop.setEnabled(running and not self.stop_requested)
        self.open_output.setEnabled(bool(self.output.text().strip()))

    def choose_files(self):
        patterns = " ".join(f"*{extension}" for extension in EXTENSIONS)
        paths, _ = QFileDialog.getOpenFileNames(self, "选择音频文件", filter=f"音频文件 ({patterns})")
        if paths:
            self.add_paths(paths)

    def choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "选择音频文件夹")
        if folder:
            self.add_paths([folder])

    def choose_output(self):
        folder = QFileDialog.getExistingDirectory(self, "选择输出目录", self.output.text())
        if folder:
            self.output.setText(str(Path(folder)))

    def show_output(self):
        folder = Path(self.output.text().strip()).expanduser().absolute()
        try:
            folder.mkdir(parents=True, exist_ok=True)
            if QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
                return
            raise OSError(f"无法打开 {folder}")
        except OSError as error:
            QMessageBox.warning(self, "打开输出目录失败", str(error))

    def highlight_drop(self, active):
        self.drop.setProperty("active", active)
        self.drop.style().unpolish(self.drop)
        self.drop.style().polish(self.drop)

    def dragEnterEvent(self, event):
        if self.worker is None and any(url.isLocalFile() for url in event.mimeData().urls()):
            self.highlight_drop(True)
            event.acceptProposedAction()

    def dragLeaveEvent(self, event):
        self.highlight_drop(False)
        event.accept()

    def dropEvent(self, event):
        self.highlight_drop(False)
        if self.worker is None:
            self.add_paths([url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()])
            event.acceptProposedAction()

    def add_paths(self, paths):
        valid = []
        for path in map(Path, paths):
            if path.is_dir() or path.is_file() and path.suffix.lower() in EXTENSIONS:
                valid.append(str(path.absolute()))
        entries = gather(valid)
        for relative_name, filename in entries:
            key = os.path.normcase(filename)
            if key in self.sources:
                continue
            self.sources.add(key)
            self.songs.append((relative_name, filename))
            row = self.table.rowCount()
            self.table.insertRow(row)
            item = QTableWidgetItem(Path(filename).name)
            item.setToolTip(filename)
            self.table.setItem(row, 0, item)
            self.table.setItem(row, 1, QTableWidgetItem("待处理"))
            self.table.setItem(row, 2, QTableWidgetItem())
        self.count.setText(f"{len(self.songs)} 首")
        self.status.setText("已加入队列" if entries else "没有找到支持的音频文件")
        self.update_controls()

    def remove_selected(self):
        rows = sorted({item.row() for item in self.table.selectedIndexes()}, reverse=True)
        for row in rows:
            _, filename = self.songs.pop(row)
            self.sources.remove(os.path.normcase(filename))
            self.table.removeRow(row)
        self.count.setText(f"{len(self.songs)} 首")
        if not self.songs:
            self.status.setText("等待添加音频")
            self.progress.setValue(0)
        self.update_controls()

    def start_conversion(self):
        output = Path(self.output.text().strip()).expanduser().absolute()
        self.worker = Conversion(list(self.songs), output, self.device.currentData(), self, mode=self.mode.currentData())
        self.worker.ready.connect(self.show_device)
        self.worker.started_file.connect(self.mark_started)
        self.worker.progress.connect(self.on_progress)
        self.worker.result.connect(self.on_result)
        self.worker.load_failed.connect(self.on_load_failed)
        self.worker.cancelled_file.connect(self.mark_cancelled)
        self.worker.finished.connect(self.on_finished)
        self.succeeded = 0
        self.failed = 0
        self.load_error = False
        self.stop_requested = False
        for row in range(self.table.rowCount()):
            self.table.item(row, 1).setText("待处理")
            item = self.table.item(row, 2)
            item.setText("")
            item.setToolTip("")
        self.status.setText("正在加载 Dettato 模型…" if self.worker.mode == "direct" else "正在加载 MSST 模型…")
        self.device_status.clear()
        self.progress.setRange(0, 0)
        self.clock.start()
        self.update_elapsed()
        self.timer.start()
        self.update_controls()
        self.worker.start()

    def show_device(self, device):
        self.device_status.setText(f"运行于 {device.upper()}")

    def mark_started(self, row):
        self.table.item(row, 1).setText("处理中")
        self.table.scrollToItem(self.table.item(row, 0))

    def on_progress(self, row, stage, done, total):
        if self.stop_requested:
            return
        stage, _, stem = stage.partition(":")
        title = STAGES[stage]
        if stem:
            title = f"{STEM_NAMES[stem]} · {title}"
        unit = "片段" if stage.startswith("separate_") else "窗口"
        progress = f"  {done}/{total} {unit}（{100 * done // total}%）" if total else "…"
        self.status.setText(f"第 {row + 1}/{len(self.songs)} 首 · {title}{progress}")
        self.progress.setRange(0, total)
        if total:
            self.progress.setValue(done)

    def on_result(self, row, artifact, error):
        self.table.item(row, 1).setText("完成" if artifact else "失败")
        item = self.table.item(row, 2)
        if artifact:
            self.succeeded += 1
            relative = Path(artifact).relative_to(self.worker.output)
            item.setText(str(relative))
            item.setToolTip(artifact)
        else:
            self.failed += 1
            item.setText(error.replace("\n", " "))
            item.setToolTip(error)

    def on_load_failed(self, error):
        self.load_error = True
        self.status.setText("模型加载失败")
        if not self.closing:
            QMessageBox.warning(self, "模型加载失败", error)

    def mark_cancelled(self, row):
        self.table.item(row, 1).setText("已停止")

    def update_elapsed(self):
        minutes, seconds = divmod(self.clock.elapsed() // 1000, 60)
        self.elapsed.setText(f"已用时 {minutes:02d}:{seconds:02d}")

    def request_stop(self):
        self.stop_requested = True
        self.worker.requestInterruption()
        self.status.setText("正在停止，等待当前步骤结束…")
        self.update_controls()

    def on_finished(self):
        self.timer.stop()
        self.update_elapsed()
        self.worker.deleteLater()
        self.worker = None
        self.progress.setRange(0, len(self.songs))
        self.progress.setValue(self.succeeded + self.failed)
        if not self.load_error:
            prefix = "已停止" if self.stop_requested else "处理结束"
            self.status.setText(f"{prefix} · {self.succeeded} 首成功，{self.failed} 首失败")
        self.update_controls()
        if self.closing:
            self.close()

    def closeEvent(self, event):
        if self.worker is None:
            event.accept()
            return
        self.closing = True
        self.request_stop()
        event.ignore()


def main() -> int:
    app = QApplication([sys.argv[0]])
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei UI", 10))
    window = Window(Path(os.environ.get("DETTATO_OUTPUT", "dettato_out")).absolute())
    window.show()
    if sys.argv[1:]:
        window.add_paths(sys.argv[1:])
        if window.songs:
            QTimer.singleShot(0, window.start_conversion)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
