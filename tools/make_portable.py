r"""打便携版发布包：deploy/DeskPet-<ver>-portable.zip

用法：
    .venv\Scripts\python.exe tools\make_portable.py

产物结构（zip 内）：
    DeskPet/
    ├─ python\            官方 embeddable Python 3.13.5 + 预装依赖（requirements.txt）
    ├─ petbot\  assets\   源码 + 运行所需美术资产
    ├─ run.py  cli.py  start.bat
    ├─ config\settings.default.json   脱敏默认配置（首启自动复制）
    └─ README.md  LICENSE

隐私纪律（脚本强制校验，命中即中止）：
    包内不得出现 .env / config\settings.json / logs\ / state\ / feedback\
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "deploy" / ".build"
DIST = ROOT / "deploy"
PY_VER = "3.13.5"  # 与开发环境一致，依赖 wheel 的 ABI 必须匹配
EMBED_URL = f"https://www.python.org/ftp/python/{PY_VER}/python-{PY_VER}-embed-amd64.zip"

# 运行所需资产（用户拍板：原图中间稿 candidates/sprite_src/source/审核 不发）
RUNTIME_ASSET_DIRS = ["sprites", "skins", "moon", "fonts", "sea", "themes"]
APP_FILES = ["run.py", "cli.py", "README.md", "LICENSE"]


def read_version() -> str:
    init = (ROOT / "petbot" / "__init__.py").read_text(encoding="utf-8")
    m = re.search(r'__version__\s*=\s*"([^"]+)"', init)
    if not m:
        sys.exit("读不到 petbot/__init__.py 的 __version__")
    return m.group(1)


def prepare_env(app: Path):
    """准备内嵌 Python + 依赖。环境只在缺失时构建，重打包直接复用。"""
    pydir = app / "python"
    if (pydir / "python.exe").exists() and (pydir / "Lib" / "site-packages" / "PySide6").exists():
        print("python 环境已就位，跳过")
        return
    zpath = DIST / ".cache" / f"python-{PY_VER}-embed.zip"
    zpath.parent.mkdir(parents=True, exist_ok=True)
    if not zpath.exists():
        print(f"下载 {EMBED_URL}")
        urllib.request.urlretrieve(EMBED_URL, zpath)
    with zipfile.ZipFile(zpath) as zf:
        zf.extractall(pydir)
    # ._pth：开启 site + 指向预装依赖 + 应用根（._pth 会禁用「脚本目录自动入
    # sys.path」的行为，必须显式加 .. 才能从 DeskPet 根导入 petbot）
    pth = next(pydir.glob("python*._pth"))
    body = pth.read_text(encoding="utf-8")
    body = body.replace("#import site", "import site")
    body += "Lib\\site-packages\n..\n"
    pth.write_text(body, encoding="utf-8")
    if not (pydir / "pythonw.exe").exists():
        print("警告：embed 包没有 pythonw.exe，start.bat 会退回 python.exe")

    print("pip install --target …")
    subprocess.run(
        [sys.executable, "-m", "pip", "install", "--target",
         str(pydir / "Lib" / "site-packages"),
         "-r", str(ROOT / "requirements.txt"), "--no-cache-dir", "--quiet",
         "-i", "https://pypi.tuna.tsinghua.edu.cn/simple"],
        check=True,
    )


def copy_app(app: Path):
    for item in APP_FILES:
        shutil.copy2(ROOT / item, app / item)
    shutil.copytree(ROOT / "petbot", app / "petbot",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    cfg = app / "config"
    cfg.mkdir()
    shutil.copy2(ROOT / "config" / "settings.default.json", cfg / "settings.default.json")
    for name in RUNTIME_ASSET_DIRS:
        src = ROOT / "assets" / name
        dst = app / "assets" / name
        if name == "sea":
            shutil.copytree(src, dst,
                            ignore=shutil.ignore_patterns("cand-*.png", "__pycache__"))
        else:
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__"))
    # 便携版入口：用内嵌 python
    (app / "start.bat").write_text(
        '@echo off\r\ncd /d "%~dp0"\r\n'
        'if exist "python\\pythonw.exe" (\r\n'
        '  start "" "%~dp0python\\pythonw.exe" "%~dp0run.py"\r\n'
        ') else (\r\n'
        '  start "" "%~dp0python\\python.exe" "%~dp0run.py"\r\n'
        ')\r\n', encoding="ascii")


def privacy_check(app: Path):
    banned = [".env", "config/settings.json", "logs", "state", "feedback", "tools/imgbox"]
    for b in banned:
        if (app / b).exists():
            sys.exit(f"隐私校验失败：包内出现了 {b}")
    print("隐私校验通过：无 .env / 用户配置 / 日志 / 收件目录")


def make_zip(app: Path, version: str) -> Path:
    out = DIST / f"DeskPet-{version}-portable.zip"
    if out.exists():
        out.unlink()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for path in sorted(app.rglob("*")):
            if path.is_file():
                zf.write(path, Path("DeskPet") / path.relative_to(app))
    return out


def reset_app(app: Path):
    """清掉上一次的应用层文件，保留 python 环境目录以便复用。"""
    if not app.exists():
        app.mkdir(parents=True)
        return
    for child in app.iterdir():
        if child.name == "python":
            continue
        if child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()


def main():
    version = read_version()
    print(f"DeskPet v{version}")
    app = BUILD / "DeskPet"
    reset_app(app)

    prepare_env(app)
    copy_app(app)
    privacy_check(app)

    out = make_zip(app, version)
    size_mb = out.stat().st_size / 1_000_000
    print(f"完成：{out}  ({size_mb:.0f} MB)")


if __name__ == "__main__":
    main()
