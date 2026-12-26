import os
from pathlib import Path

CACHE_DIR = Path(".onedrive_downloader")
CONFIG_FILE = CACHE_DIR / "aria2_config.json"
UI_CONFIG_FILE = CACHE_DIR / "ui_config.json"
TEMP_JSON_PATH = CACHE_DIR / "tmp.json"
RESULT_PATH = CACHE_DIR / "result.txt"


def hide_directory(path):
    """在 Windows 下将目录设为隐藏属性。"""
    if os.name == "nt":
        try:
            import ctypes

            FILE_ATTRIBUTE_HIDDEN = 0x02
            ret = ctypes.windll.kernel32.SetFileAttributesW(
                str(path), FILE_ATTRIBUTE_HIDDEN
            )
            if not ret:
                print(f"设置隐藏属性失败: {ctypes.get_last_error()}")
        except Exception as e:
            print(f"设置隐藏属性时出错: {e}")
