"""Runs filee-cli conversions for the ring.

filee-cli speaks a simple protocol (verified with tools/probe_filee.py):

    filee-cli convert <file> --to <fmt> --json
      stdout  one JSON summary when it finishes
      stderr  one JSON object per line while it runs:
              {"event":"progress","source":"…","fraction":0.3}
              {"event":"file","source":"…","state":"done","outputs":[…],"notice":"…"}
    exit    0 ok · 1 some failed · 2 bad arguments · 3 nothing to convert

subprocess + QThread instead of QProcess on purpose: the pet runs under
pythonw.exe (no console), and QProcess would give every conversion its own
flashing console window. CREATE_NO_WINDOW prevents that.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QObject, QThread, Signal

from . import categories

CREATE_NO_WINDOW = 0x08000000
MAX_PARALLEL = 2


def find_cli(settings_dir: str | Path | None = None) -> Path | None:
    """Locate filee-cli.exe: settings override first, then the bundled folder."""
    cands: list[Path] = []
    if settings_dir:
        d = Path(settings_dir)
        cands += [d, Path(__file__).resolve().parents[2] / d]
    root = Path(__file__).resolve().parents[2]
    cands += [root / "Filee", root.parent / "Filee"]
    for d in cands:
        for name in ("filee-cli.exe", "filee-cli"):
            p = d / name
            if p.is_file():
                return p.resolve()
    return None


class _Worker(QThread):
    """One conversion. Streams fractions, then reports the outcome."""

    progressed = Signal(float)
    finished_job = Signal(bool, list, str, str)   # ok, outputs, notice, error

    def __init__(self, cli: Path, source: str, target: str, output_dir: str = "",
                 parent=None):
        super().__init__(parent)
        self.cli = cli
        self.source = source
        self.target = target
        self.output_dir = output_dir

    def run(self) -> None:
        args = [str(self.cli), "convert", self.source] + \
               categories.cli_args(self.source, self.target) + ["--json"]
        if self.output_dir:
            args += ["-o", self.output_dir]
        kw = {}
        if sys.platform == "win32":
            kw["creationflags"] = CREATE_NO_WINDOW
        outputs: list[str] = []
        notice = ""
        error = ""
        try:
            proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    text=True, encoding="utf-8", errors="replace",
                                    bufsize=1, **kw)
        except OSError as exc:
            self.finished_job.emit(False, [], "", f"启动失败：{exc}")
            return

        # Reading stderr line by line keeps progress live; stdout stays small
        # (one summary) so it can wait in the pipe until the process ends.
        for line in proc.stderr:                     # type: ignore[union-attr]
            line = line.strip()
            if not line.startswith("{"):
                if line:
                    error = line
                continue
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            kind = ev.get("event")
            if kind == "progress":
                try:
                    self.progressed.emit(max(0.0, min(1.0, float(ev.get("fraction") or 0))))
                except (TypeError, ValueError):
                    pass
            elif kind == "file":
                if ev.get("state") == "done":
                    outputs.extend(ev.get("outputs") or [])
                elif ev.get("error"):
                    error = str(ev["error"])
                if ev.get("notice"):
                    notice = str(ev["notice"])

        summary = proc.stdout.read() if proc.stdout else ""   # type: ignore[union-attr]
        code = proc.wait()
        converted, summary_notice = _parse_summary(summary, outputs)
        if not notice:
            notice = summary_notice
        if code == 0 and converted:
            self.finished_job.emit(True, list(dict.fromkeys(outputs)), notice, "")
        else:
            self.finished_job.emit(False, [], notice, error or f"退出码 {code}")


def _parse_summary(text: str, outputs: list[str]) -> tuple[int, str]:
    """Merge the stdout summary into outputs; returns (converted, notice)."""
    text = (text or "").strip()
    if not text:
        return len(outputs), ""
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return len(outputs), ""
    notice = ""
    for f in data.get("files") or []:
        outputs.extend(f.get("outputs") or [])
        if f.get("notice"):
            notice = str(f["notice"])
    return int(data.get("converted") or 0), notice


class ConvertBridge(QObject):
    """Queue of at most MAX_PARALLEL conversions; one signal set per job."""

    progress = Signal(str, float)      # source, 0..1
    done = Signal(str, list, str)      # source, outputs, notice
    failed = Signal(str, str)          # source, message
    idle = Signal()

    def __init__(self, cli: Path | None = None, max_parallel: int = MAX_PARALLEL,
                 output_dir: str = "", parent=None):
        super().__init__(parent)
        self.cli = cli
        self.max_parallel = max(1, int(max_parallel))
        self.output_dir = output_dir
        self._running: list[_Worker] = []
        self._queue: list[tuple[str, str]] = []

    def available(self) -> bool:
        return self.cli is not None and Path(self.cli).is_file()

    def busy(self) -> bool:
        return bool(self._running or self._queue)

    def convert(self, source: str, target: str) -> bool:
        if not self.available():
            self.failed.emit(source, "找不到 filee-cli.exe")
            return False
        if any(w.source == source for w in self._running) or \
                any(s == source for s, _ in self._queue):
            self.failed.emit(source, "这个文件正在转换")
            return False
        self._queue.append((source, target))
        self._pump()
        return True

    def _pump(self) -> None:
        while self._queue and len(self._running) < self.max_parallel:
            source, target = self._queue.pop(0)
            worker = _Worker(self.cli, source, target, self.output_dir, self)
            self._running.append(worker)
            worker.progressed.connect(lambda f, s=source: self.progress.emit(s, f))
            worker.finished_job.connect(
                lambda ok, outs, notice, err, w=worker: self._finish(w, ok, outs, notice, err))
            worker.start()

    def _finish(self, worker: _Worker, ok: bool, outputs: list, notice: str, error: str) -> None:
        if worker in self._running:
            self._running.remove(worker)
        if ok:
            self.done.emit(worker.source, outputs, notice)
        else:
            self.failed.emit(worker.source, self._friendly(error))
        worker.deleteLater()
        self._pump()
        if not self.busy():
            self.idle.emit()

    @staticmethod
    def _friendly(text: str) -> str:
        low = (text or "").lower()
        for engine in ("ffmpeg", "pandoc", "libreoffice", "ghostscript", "calibre", "tesseract"):
            if engine in low:
                return f"缺 {engine} 引擎，去 Filee 装"
        if "not installed" in low or "engine" in low:
            return "缺转换引擎，去 Filee 装"
        return (text or "转换失败").strip()[:80]
