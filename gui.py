from PyQt6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, 
                            QHBoxLayout, QLineEdit, QPushButton, QTextEdit, 
                            QLabel, QTableWidget, QTableWidgetItem, QCheckBox, QMenu, QMessageBox,
                            QHeaderView, QFileDialog, QComboBox)
from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtGui import QIcon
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
    """将 auto/dark/light 解析为实际使用的图标目录名。"""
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
    return "dark"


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
            while '\n' in self._buffer:
                line, self._buffer = self._buffer.split('\n', 1)
                if line.strip():  # 只处理非空行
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
        self._fetch_worker = None
        self._push_worker = None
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
        
        # 使用version.py中定义的版本号
        self.version = f"v{__version__}"
        
        # 确保缓存目录存在
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        # 设置缓存目录为隐藏
        hide_directory(CACHE_DIR)
        self.setWindowTitle(f"OneDrive个人版下载器 {self.version}")
        self._ui_config = _load_ui_config()
        self._icon_theme = self._ui_config.get("icon_theme", "auto")
        self._apply_icon_theme(self._icon_theme, save=False)
        self.setMinimumSize(900, 700)
        
        # 设置全局字体
        app = QApplication.instance()
        font = app.font()
        font.setPointSize(11)  # 设置统一字号
        app.setFont(font)
        
        # 设置窗口样式
        self.setStyleSheet("""
            QMainWindow {
                background-color: #f5f5f5;
            }
            QTableWidget {
                background-color: white;
                border: 1px solid #ddd;
                border-radius: 4px;
                padding: 2px;
            }
            QTableWidget::item {
                padding: 8px;
            }
            QTableWidget::item:selected {
                background-color: #e3f2fd;
            }
            QLineEdit {
                padding: 8px;
                border: 1px solid #ddd;
                border-radius: 4px;
                background-color: white;
            }
            QLineEdit:focus {
                border: 1px solid #0078d4;
            }
            QTextEdit {
                border: 1px solid #ddd;
                border-radius: 4px;
                background-color: white;
                padding: 8px;
            }
            QLabel {
                color: #333;
            }
            QCheckBox {
                padding: 5px;
            }
            QCheckBox::indicator {
                width: 18px;
                height: 18px;
            }
        """)
        
        # 主布局
        main_widget = QWidget()
        self.setCentralWidget(main_widget)
        layout = QVBoxLayout()
        layout.setContentsMargins(20, 20, 20, 20)  # 设置边距
        layout.setSpacing(15)  # 设置控件间距
        main_widget.setLayout(layout)
        
        # 设置状态文本的HTML样式
        self.status_text_style = """
            <style>
            .highlight {
                color: #0078d4;
                font-size: 14pt;
                font-weight: bold;
            }
            .warning {
                color: #ff0000;
                font-size: 16pt;
                font-weight: 900;
            }
            </style>
        """
        
        # OneDrive链接输入
        link_layout = QHBoxLayout()
        self.link_input = QLineEdit()
        self.link_input.setPlaceholderText("请输入OneDrive个人版分享链接")
        self.link_input.textChanged.connect(self.validate_link)
        self.link_input.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.link_input.customContextMenuRequested.connect(self.show_context_menu)
        self.get_files_btn = QPushButton("获取文件列表")
        button_style = """
            QPushButton {
                background-color: #0078d4;
                color: white;
                border: none;
                padding: 8px 20px;
                border-radius: 3px;
                font-weight: bold;
                min-width: 120px;
            }
            QPushButton:hover {
                background-color: #106ebe;
            }
            QPushButton:pressed {
                background-color: #005a9e;
            }
            QPushButton:disabled {
                background-color: #cccccc;
                color: #666666;
            }
        """
        self.get_files_btn.setStyleSheet(button_style)
        self.get_files_btn.clicked.connect(self.get_file_list)
        self.get_files_btn.setEnabled(False)
        link_layout.addWidget(QLabel("分享链接:"))
        link_layout.addWidget(self.link_input)
        link_layout.addWidget(self.get_files_btn)
        layout.addLayout(link_layout)

        self.link_hint_label = QLabel("支持的链接格式：https://1drv.ms/*")
        self.link_hint_label.setStyleSheet("color: #666666; font-size: 9pt; padding-left: 65px;")
        layout.addWidget(self.link_hint_label)
        
        # aria2配置
        config_layout = QHBoxLayout()
        self.rpc_input = QLineEdit()
        self.rpc_input.setPlaceholderText("http://127.0.0.1:6800/jsonrpc")
        self.rpc_input.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.rpc_input.customContextMenuRequested.connect(self.show_context_menu)
        self.secret_input = QLineEdit()
        self.secret_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.secret_input.setPlaceholderText("RPC密码")
        self.secret_input.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.secret_input.customContextMenuRequested.connect(self.show_context_menu)
        config_layout.addWidget(QLabel("RPC地址:"))
        config_layout.addWidget(self.rpc_input)
        config_layout.addWidget(QLabel("密码:"))
        config_layout.addWidget(self.secret_input)
        layout.addLayout(config_layout)
        
        # 文件列表
        self.file_table = QTableWidget()
        self.file_table.setColumnCount(4)
        self.file_table.setHorizontalHeaderLabels(["选择", "文件名", "大小", "状态"])
        # 用于跟踪是否正在批量更新复选框
        self.is_batch_updating = False
        layout.addWidget(self.file_table)
        
        # 修改文件表格的样式
        self.file_table.setShowGrid(False)  # 隐藏网格线
        self.file_table.setAlternatingRowColors(True)  # 启用交替行颜色
        self.file_table.horizontalHeader().setStyleSheet("""
            QHeaderView::section {
                background-color: #f0f0f0;
                padding: 8px;
                border: none;
                border-bottom: 1px solid #ddd;
            }
        """)
        self.file_table.verticalHeader().hide()  # 隐藏垂直表头
        self.file_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.file_table.setColumnWidth(0, 60)  # 选择列宽度
        self.file_table.setColumnWidth(1, 400)  # 文件名列宽度
        self.file_table.setColumnWidth(2, 100)  # 大小列宽度
        self.file_table.setColumnWidth(3, 180)  # 状态列宽度
        self.file_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        
        # 操作按钮
        btn_layout = QHBoxLayout()
        self.select_all_btn = QPushButton("全选")
        self.select_all_btn.setStyleSheet(button_style)
        self.select_all_btn.clicked.connect(self.select_all_files)
        self.select_all_btn.setEnabled(False)
        
        # 添加导出直链按钮
        self.export_btn = QPushButton("导出直链")
        self.export_btn.setEnabled(False)
        self.export_btn.clicked.connect(self.export_links)
        self.export_btn.setStyleSheet("""
            QPushButton {
                background-color: #107c41;
                color: white;
                border: none;
                padding: 8px 24px;
                border-radius: 4px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #0b5a2d;
            }
            QPushButton:pressed {
                background-color: #094023;
            }
            QPushButton:disabled {
                background-color: #ccc;
            }
        """)
        
        self.download_btn = QPushButton("推送到Aria2")
        self.download_btn.setEnabled(False)
        self.download_btn.clicked.connect(self.download_selected)
        self.download_btn.setStyleSheet("""
            QPushButton {
                background-color: #d42828;
                color: white;
                border: none;
                padding: 8px 24px;
                border-radius: 4px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #be2020;
            }
            QPushButton:pressed {
                background-color: #9e1a1a;
            }
            QPushButton:disabled {
                background-color: #ccc;
            }
        """)
        
        btn_layout.addWidget(self.select_all_btn)
        btn_layout.addWidget(self.export_btn)
        btn_layout.addWidget(self.download_btn)
        layout.addLayout(btn_layout)
        
        # 状态显示
        status_layout = QHBoxLayout()
        
        self.status_text = QTextEdit()
        self.status_text.setReadOnly(True)
        self.status_text.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.status_text.customContextMenuRequested.connect(self.show_text_context_menu)
        self.status_text.setMinimumHeight(150)
        self.status_text.setMaximumHeight(150)
        status_font = self.status_text.font()
        status_font.setPointSize(10)
        self.status_text.setFont(status_font)
        
        # 添加图标主题切换与版本号标签
        side_layout = QVBoxLayout()
        side_layout.addStretch()

        theme_label = QLabel("图标主题")
        theme_label.setStyleSheet("color: #666666; font-size: 9pt;")
        theme_label.setAlignment(Qt.AlignmentFlag.AlignRight)

        self.icon_theme_combo = QComboBox()
        self.icon_theme_combo.addItem("跟随系统", "auto")
        self.icon_theme_combo.addItem("深色图标", "dark")
        self.icon_theme_combo.addItem("浅色图标", "light")
        idx = self.icon_theme_combo.findData(self._icon_theme)
        self.icon_theme_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.icon_theme_combo.currentIndexChanged.connect(self._on_icon_theme_changed)

        version_label = QLabel(f"版本 {self.version}")
        version_label.setStyleSheet("""
            QLabel {
                color: #666666;
                padding: 5px;
            }
        """)
        version_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom)

        side_layout.addWidget(theme_label)
        side_layout.addWidget(self.icon_theme_combo)
        side_layout.addWidget(version_label)
        
        status_layout.addWidget(self.status_text)
        status_layout.addLayout(side_layout)
        layout.addLayout(status_layout)
        
        # 加载aria2配置
        self.load_aria2_config()
        
        # 显示初始提示信息
        self.set_status_html(
            self.status_text_style + 
            '<p class="highlight">👉 请先填入<span class="warning">OneDrive个人版</span>分享链接，然后点击"获取文件列表"按钮 👈</p>' +
            '<p class="highlight">支持的链接格式：</p>' +
            '<p class="highlight">• https://1drv.ms/*</p>'
        )
    
    def _apply_icon_theme(self, theme, save=True):
        """切换窗口与应用图标主题，可选持久化。"""
        self._icon_theme = theme if theme in ("auto", "dark", "light") else "auto"
        icon = _get_app_icon(self._icon_theme)
        if icon is not None:
            self.setWindowIcon(icon)
            app = QApplication.instance()
            if app is not None:
                app.setWindowIcon(icon)
        if save:
            self._ui_config["icon_theme"] = self._icon_theme
            _save_ui_config(self._ui_config)

    def _on_icon_theme_changed(self):
        theme = self.icon_theme_combo.currentData()
        self._apply_icon_theme(theme, save=True)
        resolved = _resolve_icon_theme(theme)
        label = "深色" if resolved == "dark" else "浅色"
        self.append_status(f"已切换为{label}图标主题")

    def load_aria2_config(self):
        """自动回填已保存的 aria2 配置，不打扰用户弹窗。"""
        config = load_config()
        if config:
            self.rpc_input.setText(config.get('rpc', ''))
            self.secret_input.setText(config.get('secret', ''))
            self.append_status("已自动加载已保存的 Aria2 配置")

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
        if busy:
            self.select_all_btn.setEnabled(False)
            self.export_btn.setEnabled(False)
            self.download_btn.setEnabled(False)
        else:
            has_rows = self.file_table.rowCount() > 0
            self.select_all_btn.setEnabled(has_rows)
            self._update_selection_buttons()

    def _update_selection_buttons(self):
        row_count = self.file_table.rowCount()
        checked_count = 0
        for i in range(row_count):
            chk = self.file_table.cellWidget(i, 0)
            if isinstance(chk, QCheckBox) and chk.isChecked():
                checked_count += 1
        has_checked = checked_count > 0
        all_checked = row_count > 0 and checked_count == row_count
        self.download_btn.setEnabled(has_checked)
        self.export_btn.setEnabled(has_checked)
        self.select_all_btn.setText("取消全选" if all_checked else "全选")

    def get_file_list(self):
        """异步获取文件列表，避免阻塞 GUI 主线程。"""
        share_url = self.link_input.text().strip()
        if not share_url:
            return
        self.file_table.setRowCount(0)
        self.files_data = []
        self._set_busy(True)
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

            self.file_table.setItem(i, 1, QTableWidgetItem(item.get("rel_path") or item.get("name", "unnamed")))
            size_mb = item.get("size", 0) / 1024 / 1024
            self.file_table.setItem(i, 2, QTableWidgetItem(f"{size_mb:.2f}MB"))
            self.file_table.setItem(i, 3, QTableWidgetItem("待处理"))

        if data:
            total_size_gb = sum(item.get("size", 0) for item in data) / 1024 / 1024 / 1024
            self.append_status(f"已获取 {len(data)} 个文件，总大小: {total_size_gb:.2f}GB")
        else:
            self.append_status("未获取到任何文件")
        self._set_busy(False)

    def _on_fetch_error(self, error_msg):
        self.append_status(f"获取文件列表失败: {error_msg}")
        self._set_busy(False)
    
    def on_checkbox_changed(self, checked):
        """复选框状态改变时更新按钮状态"""
        if self.is_batch_updating:
            return
        self._update_selection_buttons()
    
    def select_all_files(self):
        """全选/取消全选"""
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
            self.append_status("请先选择要推送的文件")
            return
        
        rpc_url = self.rpc_input.text().strip()
        if not rpc_url:
            self.append_status("请输入Aria2 RPC地址")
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
        self._set_busy(True)
        self.append_status(f"开始推送 {len(selected)} 个文件到 Aria2...")

        self._push_worker = PushAria2Worker(selected, config)
        self._push_worker.item_result.connect(self._on_push_item_result)
        self._push_worker.finished_signal.connect(self._on_push_finished)
        self._push_worker.start()

    def _on_push_item_result(self, row, success, message):
        if success:
            self._last_succeeded_rows.add(row)
            self.file_table.setItem(row, 3, QTableWidgetItem(f"已推送 (GID: {message})"))
        else:
            self.file_table.setItem(row, 3, QTableWidgetItem(f"失败: {message}"))
            self.append_status(f"推送失败 [{row + 1}]: {message}")

    def _on_push_finished(self, success, fail, abort_reason):
        if abort_reason:
            self.append_status(f"推送中止: {abort_reason}（成功 {success} 个，失败 {fail} 个）")
        else:
            self.append_status(f"推送完成: 成功 {success} 个，失败 {fail} 个")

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
                    "是否保存当前的aria2配置？\n"
                    f'RPC地址: {config.get("rpc", "")}',
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                )
                if reply == QMessageBox.StandardButton.Yes:
                    save_config(config)
                    self.append_status("aria2配置已保存")

            # 仅取消勾选已成功推送的行，保留失败行方便直接重试
            self.is_batch_updating = True
            for i in self._last_succeeded_rows:
                chk = self.file_table.cellWidget(i, 0)
                if isinstance(chk, QCheckBox):
                    chk.setChecked(False)
            self.is_batch_updating = False

        self._set_busy(False)
    
    def set_status_html(self, html):
        """显式以 HTML 格式替换状态框内容。"""
        self.status_text.setHtml(html)

    def append_status(self, msg):
        """以纯文本追加状态信息，避免包含 < > 时误清空日志。"""
        self.status_text.append(msg)

    def show_status(self, msg):
        """兼容旧调用，默认按纯文本追加。"""
        self.append_status(msg)
    
    def validate_link(self, text):
        """验证输入的链接格式（仅更新提示标签，不清空状态日志）。"""
        text = text.strip()
        is_valid = self._is_valid_share_link(text)
        self.get_files_btn.setEnabled(is_valid)
        
        if not text:
            self.link_hint_label.setText("支持的链接格式：https://1drv.ms/*")
            self.link_hint_label.setStyleSheet("color: #666666; font-size: 9pt; padding-left: 65px;")
        elif not is_valid:
            self.link_hint_label.setText("请输入正确的 OneDrive 个人版短链接（以 https://1drv.ms/ 开头）")
            self.link_hint_label.setStyleSheet("color: #d42828; font-size: 9pt; padding-left: 65px;")
        else:
            self.link_hint_label.setText("✅ 链接格式正确，请点击“获取文件列表”按钮")
            self.link_hint_label.setStyleSheet("color: #107c41; font-size: 9pt; padding-left: 65px;")
    
    def closeEvent(self, event):
        """关闭窗口时请求中断并等待后台线程结束，并恢复标准输出。"""
        for worker in (self._fetch_worker, self._push_worker):
            if worker is not None and worker.isRunning():
                worker.requestInterruption()
                worker.wait(5000)
        for redirector in self._redirectors:
            redirector.restore()
        super().closeEvent(event)

    def show_context_menu(self, pos):
        """显示中文右键菜单"""
        input_widget = self.sender()  # 获取触发事件的输入框
        menu = QMenu(self)
        
        # 创建标准动作
        actions = {
            'undo': menu.addAction('撤销'),
            'redo': menu.addAction('重做'),
        }
        menu.addSeparator()
        actions.update({
            'cut': menu.addAction('剪切'),
            'copy': menu.addAction('复制'),
            'paste': menu.addAction('粘贴'),
        })
        menu.addSeparator()
        actions.update({
            'delete': menu.addAction('删除'),
            'select_all': menu.addAction('全选'),
        })
        
        # 设置动作快捷键
        actions['undo'].setShortcut('Ctrl+Z')
        actions['redo'].setShortcut('Ctrl+Y')
        actions['cut'].setShortcut('Ctrl+X')
        actions['copy'].setShortcut('Ctrl+C')
        actions['paste'].setShortcut('Ctrl+V')
        actions['select_all'].setShortcut('Ctrl+A')
        
        # 连接动作信号
        actions['undo'].triggered.connect(input_widget.undo)
        actions['redo'].triggered.connect(input_widget.redo)
        actions['cut'].triggered.connect(input_widget.cut)
        actions['copy'].triggered.connect(input_widget.copy)
        actions['paste'].triggered.connect(input_widget.paste)
        actions['delete'].triggered.connect(lambda: input_widget.del_())  # 修改删除操作
        actions['select_all'].triggered.connect(input_widget.selectAll)
        
        # 设置动作状态
        actions['undo'].setEnabled(input_widget.isUndoAvailable())
        actions['redo'].setEnabled(input_widget.isRedoAvailable())
        actions['cut'].setEnabled(input_widget.hasSelectedText())
        actions['copy'].setEnabled(input_widget.hasSelectedText())
        actions['paste'].setEnabled(QApplication.clipboard().text() != '')  # 检查剪贴板是否有文本
        actions['delete'].setEnabled(input_widget.hasSelectedText())
        actions['select_all'].setEnabled(len(input_widget.text()) > 0)
        
        # 显示菜单
        menu.exec(input_widget.mapToGlobal(pos))

    def show_text_context_menu(self, pos):
        """显示文本框的中文右键菜单"""
        text_edit = self.sender()
        menu = QMenu(self)
        
        # 创建标准动作
        actions = {
            'copy': menu.addAction('复制'),
        }
        menu.addSeparator()
        actions['select_all'] = menu.addAction('全选')
        
        # 设置动作快捷键
        actions['copy'].setShortcut('Ctrl+C')
        actions['select_all'].setShortcut('Ctrl+A')
        
        # 连接动作信号
        actions['copy'].triggered.connect(text_edit.copy)
        actions['select_all'].triggered.connect(text_edit.selectAll)
        
        # 设置动作状态
        actions['copy'].setEnabled(text_edit.textCursor().hasSelection())
        actions['select_all'].setEnabled(len(text_edit.toPlainText()) > 0)
        
        # 显示菜单
        menu.exec(text_edit.mapToGlobal(pos))

    def export_links(self):
        """导出选中文件的直链"""
        try:
            # 获取选中的文件（使用内存中的 files_data，避免与表格行号错位）
            selected = []
            for i in range(self.file_table.rowCount()):
                chk = self.file_table.cellWidget(i, 0)
                if isinstance(chk, QCheckBox) and chk.isChecked() and i < len(self.files_data):
                    selected.append(self.files_data[i])
            
            if not selected:
                self.append_status("请先选择要导出的文件")
                return
            
            save_path, _ = QFileDialog.getSaveFileName(
                self,
                "导出直链",
                os.path.abspath("直链.txt"),
                "文本文件 (*.txt);;所有文件 (*)",
            )
            if not save_path:
                return

            # 导出直链到用户选择的路径
            with open(save_path, 'w', encoding='utf-8') as f:
                for item in selected:
                    name = (item.get('rel_path') or item['name']).strip()
                    url = item['raw_url'].strip()
                    size_mb = item['size'] / 1024 / 1024
                    f.write(f"文件名：{name}\n")
                    f.write(f"大小：{size_mb:.2f}MB\n")
                    f.write(f"直链：{url}\n")
                    f.write("\n")
            
            # 显示成功提示
            msg = QMessageBox(self)
            msg.setIcon(QMessageBox.Icon.Information)
            msg.setWindowTitle("导出成功")
            msg.setText(f"直链已导出到：{save_path}")
            msg.setInformativeText("请注意：直链有效期为1小时，超时后需要重新获取！")
            msg.exec()
            
            self.append_status(f"已导出 {len(selected)} 个文件的直链到 {save_path}")
            
            # 导出成功后清空选择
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
    # 设置中文本地化
    from PyQt6.QtCore import QTranslator, QLocale
    translator = QTranslator()
    translator.load(QLocale(), "qtbase", "_", ":/qt/translations")
    app.installTranslator(translator)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())

if __name__ == "__main__":
    main()