# -*- coding: utf-8 -*-
"""Bug 反馈：把「能定位问题的环境信息」一次性打包，且**不收集文件名**。

没有版本、系统、日志尾巴和缩放设置的报告，作者只能来回追问三趟；这里
生成一段 Markdown 复制到剪贴板，用户粘到 GitHub issue 或邮件正文即可。
日志只取 `logs/scene-*.log`（场景/层级事件），**不碰** `logs/moves-*.jsonl`
—— 那里记着用户的真实文件路径。这是这条机制的隐私底线，改的时候别越过。
"""
from __future__ import annotations

import platform
import time
from pathlib import Path
from urllib.parse import quote

from . import __version__
from .applog import LOG_DIR

LOG_TAIL_LINES = 40
MAIL_URL_LIMIT = 1700      # mailto 总长上限：Windows ShellExecute 约 2k，
                           # 中文百分号编码一个字变 9 个字符，必须按最终 URL 卡


def _screens() -> str:
    """屏幕尺寸 + DPI 缩放。混屏问题全靠这一行区分。"""
    try:
        from PySide6.QtGui import QGuiApplication
        app = QGuiApplication.instance()
        if app is None:
            # 没有 Qt 事件循环（命令行里取报告）：退回系统指标，按物理像素算
            import ctypes
            gsm = ctypes.windll.user32.GetSystemMetrics
            return f"{gsm(0)}x{gsm(1)}"
        primary = QGuiApplication.primaryScreen()
        out = []
        for screen in QGuiApplication.screens():
            g = screen.geometry()
            tag = "主" if screen is primary else "副"
            out.append(f"{g.width()}x{g.height()}@{screen.devicePixelRatio():g}x({tag})")
        return " / ".join(out) or "未知"
    except Exception:                            # noqa: BLE001 - 环境信息不许抛
        return "未知"


def _log_tail(lines: int = LOG_TAIL_LINES) -> str:
    try:
        files = sorted(LOG_DIR.glob("scene-*.log"))
        if not files:
            return "（今天还没有日志）"
        raw = files[-1].read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(raw[-lines:]) or "（空）"
    except OSError as exc:
        return f"（读不到日志：{exc}）"


def collect(settings: dict, stats: dict | None = None) -> str:
    """生成完整报告（Markdown）。settings 只读几个非隐私字段。"""
    bot = settings.get("bot") or {}
    scene_on = (settings.get("scene") or {}).get("enabled", True)
    scene_stats = stats or {}
    head = [
        "### 环境（右键「反馈…」自动生成，不含文件名）",
        f"- DeskPet {__version__} / Python {platform.python_version()}",
        f"- 系统 {platform.platform()}",
        f"- 屏幕 {_screens()}",
        f"- 体型 {bot.get('scale', 100)}% · 皮肤 {bot.get('skin', 'saucer')}"
        f" · 海景 {'开' if scene_on else '关'}",
        f"- 时间 {time.strftime('%Y-%m-%d %H:%M')}",
    ]
    if scene_stats:
        tail = "（暂停中）" if scene_stats.get("paused") else ""
        head.append(f"- 场景单帧 {scene_stats.get('frame_ms', '?')}ms / "
                    f"已画 {scene_stats.get('frames', '?')} 帧{tail}")
    # 桌面结构/多屏/DPI/壁纸软件：没有这一行，海景不显示的问题只能靠猜
    try:
        from .desktop import host_probe
        head.append("- 桌面 " + host_probe.describe_fingerprint(host_probe.fingerprint()))
    except Exception:                          # noqa: BLE001
        pass
    return ("\n".join(head)
            + "\n\n### 日志尾巴\n\n```\n" + _log_tail() + "\n```\n")


def _cfg(settings: dict) -> dict:
    return settings.get("feedback") or {}


def email_of(settings: dict) -> str:
    return str(_cfg(settings).get("email") or "").strip()


def issue_url(settings: dict) -> str:
    """GitHub 新建 issue 页（带 bug 模板）。没配仓库就返回空串。"""
    repo = str(_cfg(settings).get("repo") or "").strip().rstrip("/")
    if not repo:
        return ""
    if "github.com" in repo:
        repo = repo.split("github.com", 1)[1].lstrip("/")
    repo = repo.removesuffix(".git")
    parts = [p for p in repo.split("/") if p]
    if len(parts) < 2:
        return ""
    return f"https://github.com/{parts[0]}/{parts[1]}/issues/new?template=bug.yml"


def load_env() -> dict[str, str]:
    """项目根 `.env` 的极简解析（KEY=VALUE，支持注释与引号）。

    发信/收信凭据都从这里取，**不进仓库**。分发出去的版本没有这个文件，
    发送会退回「复制 + 打开邮件」。
    """
    out: dict[str, str] = {}
    path = Path(__file__).resolve().parents[1] / ".env"
    if not path.exists():
        return out
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        out[key.strip()] = val.strip().strip('"').strip("'")
    return out


def smtp_config() -> dict | None:
    """有发信凭据就返回配置，没有返回 None（对话框据此决定按钮行为）。"""
    env = load_env()
    user = env.get("FEEDBACK_SMTP_USER") or env.get("FEEDBACK_IMAP_USER", "")
    password = env.get("FEEDBACK_SMTP_PASS") or env.get("FEEDBACK_IMAP_PASS", "")
    if not user or not password:
        return None
    return {"host": env.get("FEEDBACK_SMTP_HOST", "smtp.qq.com"),
            "port": int(env.get("FEEDBACK_SMTP_PORT", "465")),
            "user": user, "password": password}


def compose(user_text: str, settings: dict, stats: dict | None = None) -> str:
    """用户写的描述 + 自动采集的环境信息，合成一封纯文本。"""
    draft = (user_text or "").strip() or "（没写描述）"
    return f"{draft}\n\n---\n" + collect(settings, stats)


def send_report(user_text: str, settings: dict, stats: dict | None = None
                ) -> tuple[bool, str]:
    """直接 SMTP 发到 feedback.email（自己发给自己）。返回 (成功, 提示)。"""
    addr = email_of(settings)
    if not addr:
        return False, "没配置收件邮箱"
    cfg = smtp_config()
    if cfg is None:
        return False, "没配置发信凭据"
    from email.header import Header
    from email.mime.text import MIMEText
    import smtplib

    text = compose(user_text, settings, stats)
    msg = MIMEText(text, "plain", "utf-8")
    msg["Subject"] = Header(f"[DeskPet 反馈] {__version__}", "utf-8")
    msg["From"] = cfg["user"]
    msg["To"] = addr
    try:
        with smtplib.SMTP_SSL(cfg["host"], cfg["port"], timeout=12) as smtp:
            smtp.login(cfg["user"], cfg["password"])
            smtp.sendmail(cfg["user"], [addr], msg.as_string())
        return True, f"已发送到 {addr}"
    except Exception as exc:                          # noqa: BLE001 - 网络/授权都可能
        return False, f"发送失败：{type(exc).__name__}"


def mailto_url(settings: dict, env: str) -> str:
    """mailto：环境头进正文，日志尾巴留在剪贴板里让用户补粘。

    整封塞进去会超 Windows 的 mailto 长度限制，链接被截断就什么都打不开，
    所以只带头部，并且按编码后的总长反复收缩。
    """
    addr = email_of(settings)
    if not addr:
        return ""
    subject = f"[DeskPet 反馈] {__version__}"
    body = (env.split("### 日志尾巴")[0].rstrip()
            + "\n\n（日志尾巴已复制到剪贴板，Ctrl+V 补在下面）")
    url = f"mailto:{addr}?subject={quote(subject)}&body={quote(body)}"
    while len(url) > MAIL_URL_LIMIT and len(body) > 60:
        body = body[: int(len(body) * 0.8)]
        url = f"mailto:{addr}?subject={quote(subject)}&body={quote(body)}"
    return url
