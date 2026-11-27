"""Probe filee-cli behaviour the ring UI depends on.

Run:  .venv\\Scripts\\python.exe tools\\probe_filee.py
Writes probes to a temp dir; never touches the real desktop or Filee itself.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "Filee" / "filee-cli.exe"


def run(args: list[str], timeout: int = 120) -> tuple[int, str, str]:
    p = subprocess.run([str(CLI)] + args, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout,
                       creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0)
    return p.returncode, p.stdout, p.stderr


def show(tag: str, rc: int, out: str, err: str, limit: int = 900) -> None:
    print(f"\n===== {tag}  (exit {rc})")
    print("--- stdout ---")
    print(out.strip()[:limit] or "(empty)")
    print("--- stderr ---")
    print(err.strip()[:limit] or "(empty)")


def main() -> int:
    if not CLI.exists():
        print(f"missing: {CLI}")
        return 1
    tmp = Path(tempfile.mkdtemp(prefix="filee_probe_"))
    print("temp:", tmp)

    from PIL import Image
    img = Image.new("RGB", (64, 48), (32, 120, 220))
    # 中文 + 空格，验证引号/编码
    jpg = tmp / "测试 图片.jpg"
    img.save(jpg, "JPEG")
    pdf = tmp / "扫描 件.pdf"
    img.save(pdf, "PDF")
    pdf2 = tmp / "第二份.pdf"
    img.save(pdf2, "PDF")

    # 1) 中文路径 + --json 事件格式
    rc, out, err = run(["convert", str(jpg), "--to", "png", "--json"])
    show("jpg -> png --json", rc, out, err)
    made = list(tmp.glob("*.png"))
    print("产出:", [p.name for p in made])

    # 2) PDF -> DOCX 不装引擎
    rc, out, err = run(["convert", str(pdf), "--to", "docx", "--json"], timeout=180)
    show("pdf -> docx (no engines)", rc, out, err)

    # 3) PDF -> PNG（内置）
    rc, out, err = run(["convert", str(pdf), "--to", "png", "--json"], timeout=180)
    show("pdf -> png", rc, out, err)

    # 4) compress-pdf 预设（非交互）
    rc, out, err = run(["convert", str(pdf), "--preset", "compress-pdf", "--json"], timeout=180)
    show("preset compress-pdf", rc, out, err)

    # 5) 合并 PDF
    rc, out, err = run(["convert", str(pdf), str(pdf2), "--preset", "merge-pdf", "--json"], timeout=180)
    show("preset merge-pdf", rc, out, err)

    # 6) 压缩包：zip 能转什么
    rc, out, err = run(["formats", "zip", "--json"])
    show("formats zip", rc, out, err, 600)

    # 7) 图片 -> ico
    rc, out, err = run(["convert", str(jpg), "--to", "ico", "--json"])
    show("jpg -> ico", rc, out, err)

    print("\n===== 全部产出 =====")
    for p in sorted(tmp.iterdir()):
        print(f"  {p.name}  {p.stat().st_size} B")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
