"""开机自启：写 HKCU 的 Run 键。

便携包和源码都用 pythonw + run.py，避免开机弹黑框。路径每次启用时重写，
所以用户把文件夹挪走之后，下一次启动会自动改成新路径。
"""
from __future__ import annotations

import sys
import winreg
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE = "DeskPet"


def command() -> str:
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    if pyw.is_file():
        exe = pyw
    return f'"{exe}" "{ROOT / "run.py"}"'


def is_enabled() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            value, _ = winreg.QueryValueEx(key, VALUE)
        return bool(value)
    except OSError:
        return False


def set_enabled(on: bool) -> None:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                        winreg.KEY_SET_VALUE) as key:
        if on:
            winreg.SetValueEx(key, VALUE, 0, winreg.REG_SZ, command())
            return
        try:
            winreg.DeleteValue(key, VALUE)
        except FileNotFoundError:
            pass
