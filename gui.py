from PyQt6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QTextEdit,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QCheckBox,
    QMenu,
    QMessageBox,
    QHeaderView,
    QFileDialog,
    QComboBox,
    QFrame,
    QProgressBar,
)
from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtGui import QIcon, QColor
import datetime
import json
import sys
import os
import threading
import ctypes
from pathlib import Path
import onedrive_downloader
from paths import CACHE_DIR, UI_CONFIG_FILE, hide_directory
from send_to_aria2 import send_to_aria2, load_config, save_config, validate_rpc_url
from version import __version__


def _load_ui_config():
    """读取界面偏好设置，异常时返回空字典。"""
    if UI_CONFIG_FILE.exists():
        try:
            with UI_CONFIG_FILE.open("r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except (json.JSONDecodeError, OSError):
            pass
    return {}


def _save_ui_config(config):
    """保存界面偏好设置。"""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    with UI_CONFIG_FILE.open("w", encoding="utf-8") as f:
        json.dump(config, f, indent=2, ensure_ascii=False)


def _resolve_icon_theme(theme="auto"):
    """将 auto/dark/light 解析为实际使用的主题名。"""
    if theme in ("dark", "light"):
        return theme
    app = QApplication.instance()
    if app is not None and hasattr(app, "styleHints"):
        hints = app.styleHints()
        if hasattr(hints, "colorScheme"):
            scheme = hints.colorScheme()
            if scheme == Qt.ColorScheme.Light:
                return "light"
            if scheme == Qt.ColorScheme.Dark:
                return "dark"
    return "light"


def _get_app_icon(theme="auto"):
    """加载指定主题的应用图标，兼容源码运行与 Nuitka 单文件打包。"""
    resolved = _resolve_icon_theme(theme)
    filename = "icon.ico" if os.name == "nt" else "icon-256.png"
    base_dir = Path(__file__).resolve().parent
    candidates = [
        base_dir / "assets" / resolved / filename,
        base_dir / "assets" / resolved / "icon-256.png",
        base_dir / "assets" / filename,
        base_dir / "assets" / "icon-256.png",
        Path("assets") / resolved / filename,
        Path("assets") / filename,
    ]
    for path in candidates:
        if path.exists():
            icon = QIcon(str(path))
            if not icon.isNull():
                return icon
    return None


def _get_brand_pixmap(theme="auto", size=40):
    resolved = _resolve_icon_theme(theme)
    base_dir = Path(__file__).resolve().parent
    candidates = [
        base_dir / "assets" / resolved / "icon-128.png",
        base_dir / "assets" / "icon-128.png",
    ]
    for path in candidates:
        if path.exists():
            icon = QIcon(str(path))
            if not icon.isNull():
                return icon.pixmap(size, size)
    return None


def _format_size(num_bytes):
    if num_bytes >= 1024 ** 3:
        return f"{num_bytes / 1024 ** 3:.2f} GB"
    if num_bytes >= 1024 ** 2:
        return f"{num_bytes / 1024 ** 2:.2f} MB"
    if num_bytes >= 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes} B"


THEMES = {
    "light": {
        "bg": "#F3F5F9",
        "card": "#FFFFFF",
        "card_border": "#E5E9F0",
        "text": "#18212F",
        "text_muted": "#64748B",
        "input_bg": "#F8FAFC",
        "input_border": "#CBD5E1",
        "primary": "#0067C0",
        "primary_hover": "#005AA8",
        "primary_pressed": "#004C8F",
        "secondary_bg": "#F1F5F9",
        "secondary_hover": "#E2E8F0",
        "secondary_border": "#CBD5E1",
        "disabled_bg": "#E2E8F0",
        "disabled_text": "#94A3B8",
        "header_bg": "#F8FAFC",
        "row_alt": "#F8FAFC",
        "row_select": "#E0F2FE",
        "badge_bg": "#E0F2FE",
        "badge_text": "#0369A1",
        "log_bg": "#F8FAFC",
        "success": "#059669",
        "error": "#DC2626",
        "scroll_handle": "#CBD5E1",
        "scroll_hover": "#94A3B8",
    },
    "dark": {
        "bg": "#0B1120",
        "card": "#131C31",
        "card_border": "#22304A",
        "text": "#F1F5F9",
        "text_muted": "#94A3B8",
        "input_bg": "#0F172A",
        "input_border": "#2D3E5E",
        "primary": "#2563EB",
        "primary_hover": "#1D4ED8",
        "primary_pressed": "#1E40AF",
        "secondary_bg": "#1E293B",
        "secondary_hover": "#334155",
        "secondary_border": "#334155",
        "disabled_bg": "#1E293B",
        "disabled_text": "#475569",
        "header_bg": "#0F172A",
        "row_alt": "#162036",
        "row_select": "#1E3A5F",
        "badge_bg": "#1E3A5F",
        "badge_text": "#7DD3FC",
        "log_bg": "#0F172A",
        "success": "#34D399",
        "error": "#F87171",
        "scroll_handle": "#334155",
        "scroll_hover": "#475569",
    },
}


def _asset_url(filename):
    path = (Path(__file__).resolve().parent / "assets" / filename)
    return path.as_posix()


def _build_stylesheet(theme_name):
    c = THEMES[theme_name]
    check_url = _asset_url("check.svg")
    chevron_url = _asset_url(f"chevron-{theme_name}.svg")
    return f"""
        QMainWindow, QWidget#rootWidget {{
            background-color: {c['bg']};
            color: {c['text']};
        }}
        QFrame#card {{
            background-color: {c['card']};
            border: 1px solid {c['card_border']};
            border-radius: 12px;
        }}
        QLabel {{
            color: {c['text']};
            background: transparent;
        }}
        QLabel#titleLabel {{
            font-size: 16pt;
            font-weight: 700;
            color: {c['text']};
        }}
        QLabel#subtitleLabel {{
            font-size: 9pt;
            color: {c['text_muted']};
        }}
        QLabel#sectionLabel {{
            font-size: 10pt;
            font-weight: 600;
            color: {c['text']};
        }}
        QLabel#mutedLabel {{
            font-size: 9pt;
            color: {c['text_muted']};
        }}
        QLabel#versionBadge {{
            font-size: 8.5pt;
            font-weight: 600;
            color: {c['badge_text']};
            background-color: {c['badge_bg']};
            border-radius: 9px;
            padding: 2px 9px;
        }}
        QLineEdit {{
            background-color: {c['input_bg']};
            color: {c['text']};
            border: 1px solid {c['input_border']};
            border-radius: 8px;
            padding: 8px 12px;
            font-size: 10pt;
        }}
        QLineEdit:focus {{
            border: 1.5px solid {c['primary']};
            background-color: {c['card']};
        }}
        QLineEdit:disabled {{
            color: {c['disabled_text']};
            background-color: {c['disabled_bg']};
        }}
        QComboBox {{
            background-color: {c['secondary_bg']};
            color: {c['text']};
            border: 1px solid {c['secondary_border']};
            border-radius: 8px;
            padding: 5px 10px;
            font-size: 9pt;
            min-width: 96px;
        }}
        QComboBox:hover {{
            background-color: {c['secondary_hover']};
        }}
        QComboBox::drop-down {{
            border: none;
            width: 22px;
            padding-right: 4px;
        }}
        QComboBox::down-arrow {{
            image: url({chevron_url});
            width: 12px;
            height: 12px;
        }}
        QComboBox QAbstractItemView {{
            background-color: {c['card']};
            color: {c['text']};
            border: 1px solid {c['card_border']};
            border-radius: 6px;
            selection-background-color: {c['row_select']};
            selection-color: {c['text']};
        }}
        QPushButton#primaryBtn {{
            background-color: {c['primary']};
            color: #FFFFFF;
            border: none;
            border-radius: 8px;
            padding: 8px 20px;
            font-size: 10pt;
            font-weight: 600;
            min-width: 112px;
        }}
        QPushButton#primaryBtn:hover {{
            background-color: {c['primary_hover']};
        }}
        QPushButton#primaryBtn:pressed {{
            background-color: {c['primary_pressed']};
        }}
        QPushButton#primaryBtn:disabled {{
            background-color: {c['disabled_bg']};
            color: {c['disabled_text']};
        }}
        QPushButton#secondaryBtn {{
            background-color: {c['secondary_bg']};
            color: {c['text']};
            border: 1px solid {c['secondary_border']};
            border-radius: 8px;
            padding: 7px 16px;
            font-size: 9.5pt;
            font-weight: 600;
        }}
        QPushButton#secondaryBtn:hover {{
            background-color: {c['secondary_hover']};
        }}
        QPushButton#secondaryBtn:disabled {{
            background-color: {c['disabled_bg']};
            color: {c['disabled_text']};
            border-color: transparent;
        }}
        QPushButton#outlineSuccessBtn {{
            background-color: transparent;
            color: {c['success']};
            border: 1.5px solid {c['success']};
            border-radius: 8px;
            padding: 7px 18px;
            font-size: 9.5pt;
            font-weight: 600;
        }}
        QPushButton#outlineSuccessBtn:hover {{
            background-color: {c['row_alt']};
        }}
        QPushButton#outlineSuccessBtn:disabled {{
            color: {c['disabled_text']};
            border-color: {c['disabled_bg']};
        }}
        QTableWidget {{
            background-color: {c['card']};
            alternate-background-color: {c['row_alt']};
            color: {c['text']};
            border: 1px solid {c['card_border']};
            border-radius: 8px;
            gridline-color: transparent;
            selection-background-color: {c['row_select']};
            selection-color: {c['text']};
            font-size: 9.5pt;
        }}
        QTableWidget::item {{
            padding: 6px 10px;
            border-bottom: 1px solid {c['card_border']};
        }}
        QHeaderView::section {{
            background-color: {c['header_bg']};
            color: {c['text_muted']};
            font-size: 9pt;
            font-weight: 600;
            padding: 8px 10px;
            border: none;
            border-bottom: 1px solid {c['card_border']};
        }}
        QCheckBox {{
            padding-left: 17px;
            background: transparent;
        }}
        QCheckBox::indicator {{
            width: 17px;
            height: 17px;
            border-radius: 4px;
            border: 1.5px solid {c['input_border']};
            background-color: {c['card']};
        }}
        QCheckBox::indicator:checked {{
            background-color: {c['primary']};
            border-color: {c['primary']};
            image: url({check_url});
        }}
        QTextEdit#logView {{
            background-color: {c['log_bg']};
            color: {c['text_muted']};
            border: 1px solid {c['card_border']};
            border-radius: 8px;
            padding: 6px 10px;
            font-size: 9pt;
        }}
        QProgressBar {{
            background-color: {c['secondary_bg']};
            border: none;
            border-radius: 3px;
            max-height: 6px;
            min-height: 6px;
        }}
        QProgressBar::chunk {{
            background-color: {c['primary']};
            border-radius: 3px;
        }}
        QScrollBar:vertical {{
            border: none;
            background: transparent;
            width: 8px;
            margin: 2px 0;
        }}
        QScrollBar::handle:vertical {{
            background: {c['scroll_handle']};
            border-radius: 4px;
            min-height: 24px;
        }}
        QScrollBar::handle:vertical:hover {{
            background: {c['scroll_hover']};
        }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
            height: 0;
        }}
    """


class FetchFilesWorker(QThread):
    finished_signal = pyqtSignal(list)
    error_signal = pyqtSignal(str)

    def __init__(self, share_url):
        super().__init__()
        self.share_url = share_url

    def run(self):
        try:
            files = onedrive_downloader.get_onedrive_files_list(self.share_url)
            self.finished_signal.emit(files)
        except Exception as e:
            self.error_signal.emit(str(e))


class TestAria2Worker(QThread):
    result_signal = pyqtSignal(bool, str)

    def __init__(self, config):
        super().__init__()
        self.config = config

    def run(self):
        res = send_to_aria2("", "", self.config, test_connection=True)
        if "result" in res:
            ver = res["result"].get("version", "unknown") if isinstance(res["result"], dict) else str(res["result"])
            self.result_signal.emit(True, f"Aria2 连接成功 (v{ver})")
        else:
            err = res.get("error", {})
            msg = err.get("message", str(err)) if isinstance(err, dict) else str(err)
            self.result_signal.emit(False, f"Aria2 连接失败: {msg}")


class PushAria2Worker(QThread):
    item_result = pyqtSignal(int, bool, str)  # row, success, message/gid
    finished_signal = pyqtSignal(int, int, str)  # success, fail, abort_reason

    def __init__(self, tasks, config):
        super().__init__()
        self.tasks = tasks  # [(row, item_dict), ...]
        self.config = config

    def run(self):
        conn = send_to_aria2("", "", self.config, test_connection=True)
        if "error" in conn:
            msg = conn["error"].get("message", "未知错误")
            self.finished_signal.emit(0, len(self.tasks), msg)
            return

        success = 0
        fail = 0
        abort_reason = ""
        for row, item in self.tasks:
            if self.isInterruptionRequested():
                abort_reason = "已取消"
                break
            out_name = item.get("rel_path") or item["name"]
            result = send_to_aria2(out_name, item["raw_url"], self.config)
            if "result" in result:
                gid = str(result["result"])
                self.item_result.emit(row, True, gid)
                success += 1
            else:
                err = result.get("error", {})
                error_msg = err.get("message", str(err)) if isinstance(err, dict) else str(err)
                self.item_result.emit(row, False, error_msg)
                fail += 1
                if "RPC密码错误" in error_msg or "RPC地址错误" in error_msg or "Connection refused" in error_msg:
                    abort_reason = error_msg
                    break

        self.finished_signal.emit(success, fail, abort_reason)


class TextRedirector:
    def __init__(self, text_func, original_stdout, original_stderr):
        self._text_func = text_func
        self._buffer = ""
        self._lock = threading.Lock()
        self._original_stdout = original_stdout
        self._original_stderr = original_stderr

    def write(self, text):
        with self._lock:
            self._buffer += text
            while "\n" in self._buffer:
                line, self._buffer = self._buffer.split("\n", 1)
                if line.strip():
                    self._text_func(line.strip())

    def flush(self):
        with self._lock:
            if self._buffer.strip():
                self._text_func(self._buffer.strip())
                self._buffer = ""

    def isatty(self):
        return False

    @property
    def encoding(self):
        return "utf-8"

    def restore(self):
        if sys.stdout is self:
            sys.stdout = self._original_stdout
        if sys.stderr is self:
            sys.stderr = self._original_stderr

    def __del__(self):
        self.restore()


class MainWindow(QMainWindow):
    log_signal = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.files_data = []
        self._last_succeeded_rows = set()
        self._push_total = 0
        self._push_done = 0
        self._fetch_worker = None
        self._push_worker = None
        self._test_worker = None
        self.is_batch_updating = False
        self.log_signal.connect(self.append_status)

        # 只在GUI模式下重定向输出（兼容 Windows 无控制台打包模式下 sys.stdout 为 None）
        self._redirectors = []
        orig_stdout, orig_stderr = sys.stdout, sys.stderr
        if orig_stdout is None or not orig_stdout.isatty():
            r_out = TextRedirector(self.log_signal.emit, orig_stdout, orig_stderr)
            sys.stdout = r_out
            self._redirectors.append(r_out)
        if orig_stderr is None or not orig_stderr.isatty():
            r_err = TextRedirector(self.log_signal.emit, orig_stdout, orig_stderr)
            sys.stderr = r_err
            self._redirectors.append(r_err)

        self.version = f"v{__version__}"
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        hide_directory(CACHE_DIR)

        self._ui_config = _load_ui_config()
        self._icon_theme = self._ui_config.get("icon_theme", "auto")

        self.setWindowTitle(f"OneDrive个人版下载器 {self.version}")
        self.setMinimumSize(940, 720)

        app = QApplication.instance()
        if app is not None:
            font = app.font()
            font.setPointSize(10)
            app.setFont(font)

        self._build_ui()
        self._apply_icon_theme(self._icon_theme, save=False)
        self.load_aria2_config()
        self.append_status("就绪：请输入 OneDrive 个人版分享链接（https://1drv.ms/...）并点击获取。")

    def _build_ui(self):
        root = QWidget()
        root.setObjectName("rootWidget")
        self.setCentralWidget(root)

        main_layout = QVBoxLayout(root)
        main_layout.setContentsMargins(20, 16, 20, 16)
        main_layout.setSpacing(12)

        # 1. 顶部品牌栏
        header_layout = QHBoxLayout()
        header_layout.setSpacing(12)

        self.brand_icon_label = QLabel()
        self.brand_icon_label.setFixedSize(42, 42)
        self.brand_icon_label.setScaledContents(True)

        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        title_label = QLabel("OneDrive 个人版下载器")
        title_label.setObjectName("titleLabel")
        version_badge = QLabel(self.version)
        version_badge.setObjectName("versionBadge")
        title_row.addWidget(title_label)
        title_row.addWidget(version_badge)
        title_row.addStretch()

        subtitle_label = QLabel("支持新版 1drv.ms 文件夹与单文件分享 · 自动分页 · 推送 Aria2")
        subtitle_label.setObjectName("subtitleLabel")
        title_col.addLayout(title_row)
        title_col.addWidget(subtitle_label)

        theme_col = QHBoxLayout()
        theme_col.setSpacing(8)
        theme_label = QLabel("外观")
        theme_label.setObjectName("mutedLabel")
        self.icon_theme_combo = QComboBox()
        self.icon_theme_combo.addItem("跟随系统", "auto")
        self.icon_theme_combo.addItem("深色主题", "dark")
        self.icon_theme_combo.addItem("浅色主题", "light")
        idx = self.icon_theme_combo.findData(self._icon_theme)
        self.icon_theme_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.icon_theme_combo.currentIndexChanged.connect(self._on_icon_theme_changed)
        theme_col.addWidget(theme_label)
        theme_col.addWidget(self.icon_theme_combo)

        header_layout.addWidget(self.brand_icon_label)
        header_layout.addLayout(title_col, 1)
        header_layout.addLayout(theme_col)
        main_layout.addLayout(header_layout)

        # 2. 分享链接卡片
        link_card = QFrame()
        link_card.setObjectName("card")
        link_card_layout = QVBoxLayout(link_card)
        link_card_layout.setContentsMargins(16, 14, 16, 12)
        link_card_layout.setSpacing(6)

        link_row = QHBoxLayout()
        link_row.setSpacing(10)
        link_title = QLabel("分享链接")
        link_title.setObjectName("sectionLabel")
        link_title.setFixedWidth(64)
        self.link_input = QLineEdit()
        self.link_input.setPlaceholderText("粘贴 OneDrive 个人版短链接，例如 https://1drv.ms/...")
        self.link_input.textChanged.connect(self.validate_link)
        self.link_input.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.link_input.customContextMenuRequested.connect(self.show_context_menu)
        self.get_files_btn = QPushButton("获取文件列表")
        self.get_files_btn.setObjectName("primaryBtn")
        self.get_files_btn.clicked.connect(self.get_file_list)
        self.get_files_btn.setEnabled(False)

        link_row.addWidget(link_title)
        link_row.addWidget(self.link_input, 1)
        link_row.addWidget(self.get_files_btn)
        link_card_layout.addLayout(link_row)

        self.link_hint_label = QLabel("支持的链接格式：https://1drv.ms/*")
        self.link_hint_label.setObjectName("mutedLabel")
        self.link_hint_label.setContentsMargins(74, 0, 0, 0)
        link_card_layout.addWidget(self.link_hint_label)
        main_layout.addWidget(link_card)

        # 3. Aria2 配置卡片
        config_card = QFrame()
        config_card.setObjectName("card")
        config_row = QHBoxLayout(config_card)
        config_row.setContentsMargins(16, 12, 16, 12)
        config_row.setSpacing(10)

        rpc_label = QLabel("Aria2 RPC")
        rpc_label.setObjectName("sectionLabel")
        rpc_label.setFixedWidth(64)
        self.rpc_input = QLineEdit()
        self.rpc_input.setPlaceholderText("http://127.0.0.1:6800/jsonrpc")
        self.rpc_input.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.rpc_input.customContextMenuRequested.connect(self.show_context_menu)

        secret_label = QLabel("密码")
        secret_label.setObjectName("sectionLabel")
        self.secret_input = QLineEdit()
        self.secret_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.secret_input.setPlaceholderText("留空表示无密码")
        self.secret_input.setFixedWidth(180)
        self.secret_input.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.secret_input.customContextMenuRequested.connect(self.show_context_menu)

        self.test_rpc_btn = QPushButton("测试连接")
        self.test_rpc_btn.setObjectName("secondaryBtn")
        self.test_rpc_btn.clicked.connect(self.test_aria2_connection)

        config_row.addWidget(rpc_label)
        config_row.addWidget(self.rpc_input, 1)
        config_row.addWidget(secret_label)
        config_row.addWidget(self.secret_input)
        config_row.addWidget(self.test_rpc_btn)
        main_layout.addWidget(config_card)

        # 4. 文件列表卡片
        table_card = QFrame()
        table_card.setObjectName("card")
        table_card_layout = QVBoxLayout(table_card)
        table_card_layout.setContentsMargins(14, 12, 14, 12)
        table_card_layout.setSpacing(10)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(10)
        list_title = QLabel("文件列表")
        list_title.setObjectName("sectionLabel")
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("筛选文件名...")
        self.search_input.setFixedWidth(240)
        self.search_input.textChanged.connect(self._filter_table)

        toolbar.addWidget(list_title)
        toolbar.addStretch()
        toolbar.addWidget(self.search_input)
        table_card_layout.addLayout(toolbar)

        self.file_table = QTableWidget()
        self.file_table.setColumnCount(4)
        self.file_table.setHorizontalHeaderLabels(["选择", "文件名", "大小", "状态"])
        self.file_table.horizontalHeaderItem(2).setTextAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self.file_table.setShowGrid(False)
        self.file_table.setAlternatingRowColors(True)
        self.file_table.verticalHeader().hide()
        self.file_table.verticalHeader().setDefaultSectionSize(40)
        self.file_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.file_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.file_table.setColumnWidth(0, 56)
        self.file_table.setColumnWidth(2, 110)
        self.file_table.setColumnWidth(3, 190)
        header = self.file_table.horizontalHeader()
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        table_card_layout.addWidget(self.file_table, 1)

        # 操作栏
        action_bar = QHBoxLayout()
        action_bar.setSpacing(10)
        self.select_all_btn = QPushButton("全选")
        self.select_all_btn.setObjectName("secondaryBtn")
        self.select_all_btn.clicked.connect(self.select_all_files)
        self.select_all_btn.setEnabled(False)

        self.selection_summary_label = QLabel("未选择文件")
        self.selection_summary_label.setObjectName("mutedLabel")

        self.export_btn = QPushButton("导出直链")
        self.export_btn.setObjectName("outlineSuccessBtn")
        self.export_btn.setEnabled(False)
        self.export_btn.clicked.connect(self.export_links)

        self.download_btn = QPushButton("推送到 Aria2")
        self.download_btn.setObjectName("primaryBtn")
        self.download_btn.setEnabled(False)
        self.download_btn.clicked.connect(self.download_selected)

        action_bar.addWidget(self.select_all_btn)
        action_bar.addWidget(self.selection_summary_label)
        action_bar.addStretch()
        action_bar.addWidget(self.export_btn)
        action_bar.addWidget(self.download_btn)
        table_card_layout.addLayout(action_bar)

        main_layout.addWidget(table_card, 1)

        # 5. 进度条 + 日志面板
        log_card = QFrame()
        log_card.setObjectName("card")
        log_card_layout = QVBoxLayout(log_card)
        log_card_layout.setContentsMargins(14, 10, 14, 10)
        log_card_layout.setSpacing(6)

        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.hide()
        log_card_layout.addWidget(self.progress_bar)

        self.status_text = QTextEdit()
        self.status_text.setObjectName("logView")
        self.status_text.setReadOnly(True)
        self.status_text.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.status_text.customContextMenuRequested.connect(self.show_text_context_menu)
        self.status_text.setFixedHeight(106)
        log_card_layout.addWidget(self.status_text)

        main_layout.addWidget(log_card)

    def _apply_icon_theme(self, theme, save=True):
        """同时切换应用图标、品牌图与整体深浅色 UI 主题。"""
        self._icon_theme = theme if theme in ("auto", "dark", "light") else "auto"
        resolved = _resolve_icon_theme(self._icon_theme)
        self.setStyleSheet(_build_stylesheet(resolved))

        icon = _get_app_icon(self._icon_theme)
        if icon is not None:
            self.setWindowIcon(icon)
            app = QApplication.instance()
            if app is not None:
                app.setWindowIcon(icon)

        pixmap = _get_brand_pixmap(self._icon_theme, 42)
        if pixmap is not None:
            self.brand_icon_label.setPixmap(pixmap)

        if save:
            self._ui_config["icon_theme"] = self._icon_theme
            _save_ui_config(self._ui_config)

    def _on_icon_theme_changed(self):
        theme = self.icon_theme_combo.currentData()
        self._apply_icon_theme(theme, save=True)
        resolved = _resolve_icon_theme(theme)
        label = "深色" if resolved == "dark" else "浅色"
        self.append_status(f"已切换为{label}主题与图标")

    def _filter_table(self, query):
        keyword = query.strip().lower()
        for row in range(self.file_table.rowCount()):
            item = self.file_table.item(row, 1)
            text = item.text().lower() if item else ""
            self.file_table.setRowHidden(row, bool(keyword) and keyword not in text)

    def _palette(self):
        return THEMES[_resolve_icon_theme(self._icon_theme)]

    def _set_status_cell(self, row, text, kind="muted"):
        cell = QTableWidgetItem(text)
        p = self._palette()
        if kind == "success":
            cell.setForeground(QColor(p["success"]))
        elif kind == "error":
            cell.setForeground(QColor(p["error"]))
        else:
            cell.setForeground(QColor(p["text_muted"]))
        self.file_table.setItem(row, 3, cell)

    def load_aria2_config(self):
        """自动回填已保存的 aria2 配置，不打扰用户弹窗。"""
        config = load_config()
        if config:
            self.rpc_input.setText(config.get("rpc", ""))
            self.secret_input.setText(config.get("secret", ""))
            self.append_status("已自动加载已保存的 Aria2 配置。")

    @staticmethod
    def _is_valid_share_link(text):
        text = text.strip()
        prefix = "https://1drv.ms/"
        return text.startswith(prefix) and len(text) > len(prefix)

    def _set_busy(self, busy):
        """切换任务执行期间的按钮禁用状态，避免重复触发。"""
        self.get_files_btn.setEnabled(
            (not busy) and self._is_valid_share_link(self.link_input.text())
        )
        self.link_input.setEnabled(not busy)
        self.test_rpc_btn.setEnabled(not busy)
        if busy:
            self.select_all_btn.setEnabled(False)
            self.export_btn.setEnabled(False)
            self.download_btn.setEnabled(False)
        else:
            self.progress_bar.hide()
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(0)
            has_rows = self.file_table.rowCount() > 0
            self.select_all_btn.setEnabled(has_rows)
            self._update_selection_buttons()

    def _update_selection_buttons(self):
        row_count = self.file_table.rowCount()
        checked_count = 0
        checked_bytes = 0
        for i in range(row_count):
            chk = self.file_table.cellWidget(i, 0)
            if isinstance(chk, QCheckBox) and chk.isChecked():
                checked_count += 1
                if i < len(self.files_data):
                    checked_bytes += self.files_data[i].get("size", 0)
        has_checked = checked_count > 0
        all_checked = row_count > 0 and checked_count == row_count
        self.download_btn.setEnabled(has_checked)
        self.export_btn.setEnabled(has_checked)
        self.select_all_btn.setText("取消全选" if all_checked else "全选")
        if row_count == 0:
            self.selection_summary_label.setText("未选择文件")
        elif checked_count == 0:
            self.selection_summary_label.setText(f"共 {row_count} 个文件，未选择")
        else:
            self.selection_summary_label.setText(
                f"已选 {checked_count} / {row_count} · {_format_size(checked_bytes)}"
            )

    def test_aria2_connection(self):
        rpc_url = self.rpc_input.text().strip()
        if not rpc_url:
            self.append_status("请输入 Aria2 RPC 地址。")
            return
        url_error = validate_rpc_url(rpc_url)
        if url_error:
            self.append_status(url_error)
            return
        config = {"rpc": rpc_url, "secret": self.secret_input.text().strip()}
        self.test_rpc_btn.setEnabled(False)
        self.append_status("正在测试 Aria2 RPC 连接...")
        self._test_worker = TestAria2Worker(config)
        self._test_worker.result_signal.connect(self._on_test_rpc_result)
        self._test_worker.start()

    def _on_test_rpc_result(self, ok, message):
        self.test_rpc_btn.setEnabled(True)
        self.append_status(("✅ " if ok else "❌ ") + message)

    def get_file_list(self):
        """异步获取文件列表，避免阻塞 GUI 主线程。"""
        share_url = self.link_input.text().strip()
        if not share_url:
            return
        self.file_table.setRowCount(0)
        self.files_data = []
        self._set_busy(True)
        self.progress_bar.setRange(0, 0)
        self.progress_bar.show()
        self.append_status(f"正在解析分享链接: {share_url}")

        self._fetch_worker = FetchFilesWorker(share_url)
        self._fetch_worker.finished_signal.connect(self._on_fetch_finished)
        self._fetch_worker.error_signal.connect(self._on_fetch_error)
        self._fetch_worker.start()

    def _on_fetch_finished(self, data):
        self.files_data = data
        self.file_table.setRowCount(len(data))
        for i, item in enumerate(data):
            chk = QCheckBox()
            chk.toggled.connect(self.on_checkbox_changed)
            self.file_table.setCellWidget(i, 0, chk)

            name_item = QTableWidgetItem(item.get("rel_path") or item.get("name", "unnamed"))
            self.file_table.setItem(i, 1, name_item)

            size_item = QTableWidgetItem(_format_size(item.get("size", 0)))
            size_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.file_table.setItem(i, 2, size_item)

            self._set_status_cell(i, "待处理", "muted")

        if data:
            total_size = sum(item.get("size", 0) for item in data)
            self.append_status(f"已获取 {len(data)} 个文件，总大小 {_format_size(total_size)}。")
        else:
            self.append_status("未获取到任何文件。")
        self._filter_table(self.search_input.text())
        self._set_busy(False)

    def _on_fetch_error(self, error_msg):
        self.append_status(f"获取文件列表失败: {error_msg}")
        self._set_busy(False)

    def on_checkbox_changed(self, checked):
        if self.is_batch_updating:
            return
        self._update_selection_buttons()

    def select_all_files(self):
        row_count = self.file_table.rowCount()
        checked_count = sum(
            1
            for i in range(row_count)
            if isinstance(self.file_table.cellWidget(i, 0), QCheckBox)
            and self.file_table.cellWidget(i, 0).isChecked()
        )
        new_state = not (row_count > 0 and checked_count == row_count)

        self.is_batch_updating = True
        for i in range(row_count):
            chk = self.file_table.cellWidget(i, 0)
            if isinstance(chk, QCheckBox):
                chk.setChecked(new_state)
        self.is_batch_updating = False
        self._update_selection_buttons()

    def download_selected(self):
        """异步推送选中的文件到 Aria2。"""
        selected = []
        for i in range(self.file_table.rowCount()):
            chk = self.file_table.cellWidget(i, 0)
            if isinstance(chk, QCheckBox) and chk.isChecked() and i < len(self.files_data):
                selected.append((i, self.files_data[i]))

        if not selected:
            self.append_status("请先选择要推送的文件。")
            return

        rpc_url = self.rpc_input.text().strip()
        if not rpc_url:
            self.append_status("请输入 Aria2 RPC 地址。")
            return

        url_error = validate_rpc_url(rpc_url)
        if url_error:
            self.append_status(url_error)
            return

        config = {
            "rpc": rpc_url,
            "secret": self.secret_input.text().strip(),
        }
        self._pending_config = config
        self._last_succeeded_rows = set()
        self._push_total = len(selected)
        self._push_done = 0
        self._set_busy(True)
        self.progress_bar.setRange(0, self._push_total)
        self.progress_bar.setValue(0)
        self.progress_bar.show()
        self.append_status(f"开始推送 {len(selected)} 个文件到 Aria2...")

        self._push_worker = PushAria2Worker(selected, config)
        self._push_worker.item_result.connect(self._on_push_item_result)
        self._push_worker.finished_signal.connect(self._on_push_finished)
        self._push_worker.start()

    def _on_push_item_result(self, row, success, message):
        self._push_done += 1
        if self._push_total > 0:
            self.progress_bar.setValue(self._push_done)
        if success:
            self._last_succeeded_rows.add(row)
            self._set_status_cell(row, f"已推送 ({message})", "success")
        else:
            self._set_status_cell(row, f"失败: {message}", "error")
            self.append_status(f"推送失败 [{row + 1}]: {message}")

    def _on_push_finished(self, success, fail, abort_reason):
        if abort_reason:
            self.append_status(f"推送中止: {abort_reason}（成功 {success}，失败 {fail}）")
        else:
            self.append_status(f"推送完成：成功 {success} 个，失败 {fail} 个。")

        if success > 0:
            config = getattr(self, "_pending_config", {})
            saved = load_config() or {}
            config_changed = (
                saved.get("rpc") != config.get("rpc")
                or saved.get("secret") != config.get("secret")
            )
            if config_changed:
                reply = QMessageBox.question(
                    self,
                    "保存配置",
                    f"是否保存当前的 Aria2 配置？\nRPC地址: {config.get('rpc', '')}",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                )
                if reply == QMessageBox.StandardButton.Yes:
                    save_config(config)
                    self.append_status("Aria2 配置已保存。")

            # 仅取消勾选已成功推送的行，保留失败行方便直接重试
            self.is_batch_updating = True
            for i in self._last_succeeded_rows:
                chk = self.file_table.cellWidget(i, 0)
                if isinstance(chk, QCheckBox):
                    chk.setChecked(False)
            self.is_batch_updating = False

        self._set_busy(False)

    def set_status_html(self, html):
        self.status_text.setHtml(html)

    def append_status(self, msg):
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        self.status_text.append(f"[{ts}] {msg}")

    def show_status(self, msg):
        self.append_status(msg)

    def validate_link(self, text):
        text = text.strip()
        is_valid = self._is_valid_share_link(text)
        self.get_files_btn.setEnabled(is_valid)
        p = self._palette()

        if not text:
            self.link_hint_label.setText("支持的链接格式：https://1drv.ms/*")
            self.link_hint_label.setStyleSheet(f"color: {p['text_muted']}; font-size: 9pt;")
        elif not is_valid:
            self.link_hint_label.setText("请输入有效的 OneDrive 个人版短链接（以 https://1drv.ms/ 开头）")
            self.link_hint_label.setStyleSheet(f"color: {p['error']}; font-size: 9pt;")
        else:
            self.link_hint_label.setText("链接格式正确，点击“获取文件列表”开始解析")
            self.link_hint_label.setStyleSheet(f"color: {p['success']}; font-size: 9pt;")

    def closeEvent(self, event):
        for worker in (self._fetch_worker, self._push_worker, self._test_worker):
            if worker is not None and worker.isRunning():
                worker.requestInterruption()
                worker.wait(5000)
        for redirector in self._redirectors:
            redirector.restore()
        super().closeEvent(event)

    def show_context_menu(self, pos):
        input_widget = self.sender()
        menu = QMenu(self)
        actions = {
            "undo": menu.addAction("撤销"),
            "redo": menu.addAction("重做"),
        }
        menu.addSeparator()
        actions.update({
            "cut": menu.addAction("剪切"),
            "copy": menu.addAction("复制"),
            "paste": menu.addAction("粘贴"),
        })
        menu.addSeparator()
        actions.update({
            "delete": menu.addAction("删除"),
            "select_all": menu.addAction("全选"),
        })

        actions["undo"].setShortcut("Ctrl+Z")
        actions["redo"].setShortcut("Ctrl+Y")
        actions["cut"].setShortcut("Ctrl+X")
        actions["copy"].setShortcut("Ctrl+C")
        actions["paste"].setShortcut("Ctrl+V")
        actions["select_all"].setShortcut("Ctrl+A")

        actions["undo"].triggered.connect(input_widget.undo)
        actions["redo"].triggered.connect(input_widget.redo)
        actions["cut"].triggered.connect(input_widget.cut)
        actions["copy"].triggered.connect(input_widget.copy)
        actions["paste"].triggered.connect(input_widget.paste)
        actions["delete"].triggered.connect(lambda: input_widget.del_())
        actions["select_all"].triggered.connect(input_widget.selectAll)

        actions["undo"].setEnabled(input_widget.isUndoAvailable())
        actions["redo"].setEnabled(input_widget.isRedoAvailable())
        actions["cut"].setEnabled(input_widget.hasSelectedText())
        actions["copy"].setEnabled(input_widget.hasSelectedText())
        actions["paste"].setEnabled(QApplication.clipboard().text() != "")
        actions["delete"].setEnabled(input_widget.hasSelectedText())
        actions["select_all"].setEnabled(len(input_widget.text()) > 0)
        menu.exec(input_widget.mapToGlobal(pos))

    def show_text_context_menu(self, pos):
        text_edit = self.sender()
        menu = QMenu(self)
        actions = {"copy": menu.addAction("复制")}
        menu.addSeparator()
        actions["select_all"] = menu.addAction("全选")
        actions["copy"].setShortcut("Ctrl+C")
        actions["select_all"].setShortcut("Ctrl+A")
        actions["copy"].triggered.connect(text_edit.copy)
        actions["select_all"].triggered.connect(text_edit.selectAll)
        actions["copy"].setEnabled(text_edit.textCursor().hasSelection())
        actions["select_all"].setEnabled(len(text_edit.toPlainText()) > 0)
        menu.exec(text_edit.mapToGlobal(pos))

    def export_links(self):
        try:
            selected = []
            for i in range(self.file_table.rowCount()):
                chk = self.file_table.cellWidget(i, 0)
                if isinstance(chk, QCheckBox) and chk.isChecked() and i < len(self.files_data):
                    selected.append(self.files_data[i])

            if not selected:
                self.append_status("请先选择要导出的文件。")
                return

            save_path, _ = QFileDialog.getSaveFileName(
                self,
                "导出直链",
                os.path.abspath("直链.txt"),
                "文本文件 (*.txt);;所有文件 (*)",
            )
            if not save_path:
                return

            with open(save_path, "w", encoding="utf-8") as f:
                for item in selected:
                    name = (item.get("rel_path") or item["name"]).strip()
                    url = item["raw_url"].strip()
                    size_mb = item["size"] / 1024 / 1024
                    f.write(f"文件名：{name}\n")
                    f.write(f"大小：{size_mb:.2f}MB\n")
                    f.write(f"直链：{url}\n\n")

            msg = QMessageBox(self)
            msg.setIcon(QMessageBox.Icon.Information)
            msg.setWindowTitle("导出成功")
            msg.setText(f"直链已导出到：{save_path}")
            msg.setInformativeText("请注意：直链有效期为 1 小时，超时后需要重新获取！")
            msg.exec()

            self.append_status(f"已导出 {len(selected)} 个文件的直链到 {save_path}")

            self.is_batch_updating = True
            for i in range(self.file_table.rowCount()):
                chk = self.file_table.cellWidget(i, 0)
                if isinstance(chk, QCheckBox):
                    chk.setChecked(False)
            self.is_batch_updating = False
            self._update_selection_buttons()
        except Exception as e:
            self.append_status(f"导出失败: {str(e)}")


def main():
    if os.name == "nt":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "goukey.onedrive-downloader"
            )
        except Exception:
            pass
    app = QApplication(sys.argv)
    ui_config = _load_ui_config()
    icon = _get_app_icon(ui_config.get("icon_theme", "auto"))
    if icon is not None:
        app.setWindowIcon(icon)
    from PyQt6.QtCore import QTranslator, QLocale
    translator = QTranslator()
    translator.load(QLocale(), "qtbase", "_", ":/qt/translations")
    app.installTranslator(translator)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
