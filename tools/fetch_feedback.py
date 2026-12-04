# -*- coding: utf-8 -*-
"""把专用反馈邮箱（IMAP）里的新邮件抓成本地 md，交给 agent 直接分析。

    .venv\\Scripts\\python.exe tools\\fetch_feedback.py          # 只抓新的
    .venv\\Scripts\\python.exe tools\\fetch_feedback.py --days 30   # 补抓最近 30 天
    .venv\\Scripts\\python.exe tools\\fetch_feedback.py --list      # 只列不抓

凭据放项目根的 `.env`（已 gitignore，不进仓库）：

    FEEDBACK_IMAP_USER=deskpet.bug@qq.com
    FEEDBACK_IMAP_PASS=QQ邮箱的 IMAP 授权码（不是登录密码）
    FEEDBACK_IMAP_HOST=imap.qq.com        # 可选，默认就是 QQ

产物：`feedback/inbox/<日期>-<uid>.md`，附件落到 `feedback/inbox/files/`，
已抓到哪条记在 `feedback/.state.json`，重复跑不会重复落盘。
"""
from __future__ import annotations

import argparse
import email
import html
import imaplib
import json
import re
import sys
import time
from email.header import decode_header
from email.utils import parsedate_to_datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INBOX = ROOT / "feedback" / "inbox"
FILES = INBOX / "files"
STATE = ROOT / "feedback" / ".state.json"

DEFAULT_HOST = "imap.qq.com"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from petbot.feedback import load_env  # noqa: E402 - 与对话框共用同一份 .env 解析


def _decode(raw) -> str:
    if raw is None:
        return ""
    parts = []
    for chunk, enc in decode_header(raw):
        if isinstance(chunk, bytes):
            parts.append(chunk.decode(enc or "utf-8", errors="replace"))
        else:
            parts.append(chunk)
    return "".join(parts).strip()


def _body_text(msg) -> str:
    """优先 text/plain；只有 HTML 就粗暴去标签（够读，不追求还原排版）。"""
    plain = ""
    html_part = ""
    for part in msg.walk():
        if part.get_content_maintype() == "multipart":
            continue
        ctype = part.get_content_type()
        if part.get_filename():
            continue
        try:
            payload = part.get_payload(decode=True) or b""
            text = payload.decode(part.get_content_charset() or "utf-8",
                                  errors="replace")
        except (LookupError, UnicodeDecodeError):
            text = str(part.get_payload())
        if ctype == "text/plain" and not plain:
            plain = text
        elif ctype == "text/html" and not html_part:
            html_part = text
    if plain.strip():
        return plain
    text = re.sub(r"(?i)<br\s*/?>", "\n", html_part)
    text = re.sub(r"(?i)</(p|div|tr|li)>", "\n", text)
    text = re.sub(r"<[^>]+>", "", text)
    return html.unescape(text)


def _save_attachments(msg, uid: int) -> list[str]:
    saved: list[str] = []
    for part in msg.walk():
        name = part.get_filename()
        if not name:
            continue
        safe = re.sub(r'[\\/:*?"<>|]', "_", _decode(name))[:80] or "attachment"
        FILES.mkdir(parents=True, exist_ok=True)
        target = FILES / f"{uid}-{safe}"
        target.write_bytes(part.get_payload(decode=True) or b"")
        saved.append(f"files/{target.name}")
    return saved


def _load_state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"last_uid": 0}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=0,
                    help="补抓最近 N 天（0 = 只抓上次之后的新邮件）")
    ap.add_argument("--list", action="store_true", help="只列出邮件，不落盘")
    args = ap.parse_args()

    env = load_env()
    user = env.get("FEEDBACK_IMAP_USER", "")
    password = env.get("FEEDBACK_IMAP_PASS", "")
    host = env.get("FEEDBACK_IMAP_HOST", DEFAULT_HOST)
    if not user or not password:
        print("缺凭据：在项目根建 .env，写 FEEDBACK_IMAP_USER / FEEDBACK_IMAP_PASS\n"
              "（QQ 邮箱：设置 → 账号 → 开启 IMAP，生成授权码，别填登录密码）")
        return 1

    state = _load_state()
    last_uid = 0 if args.days else int(state.get("last_uid", 0))

    imap = imaplib.IMAP4_SSL(host, 993)
    try:
        imap.login(user, password)
        imap.select("INBOX")
        if args.days:
            since = time.strftime("%d-%b-%Y", time.localtime(
                time.time() - args.days * 86400))
            typ, data = imap.uid("search", None, f'(SINCE "{since}")')
        else:
            typ, data = imap.uid("search", None, "ALL")
        uids = [int(u) for u in (data[0] or b"").split() if u.isdigit()]
        pending = [u for u in uids if u > last_uid]
        if not pending:
            print("没有新邮件。")
            return 0

        INBOX.mkdir(parents=True, exist_ok=True)
        newest = last_uid
        for uid in sorted(pending):
            typ, raw = imap.uid("fetch", str(uid), "(RFC822)")
            if typ != "OK" or not raw or not isinstance(raw[0], tuple):
                continue
            msg = email.message_from_bytes(raw[0][1])
            subject = _decode(msg.get("Subject")) or "(无主题)"
            sender = _decode(msg.get("From"))
            try:
                when = parsedate_to_datetime(msg.get("Date", "")).strftime(
                    "%Y-%m-%d %H:%M")
            except (TypeError, ValueError):
                when = "?"
            if args.list:
                print(f"#{uid}  {when}  {sender}  {subject}")
                continue
            files = _save_attachments(msg, uid)
            day = when[:10].replace("-", "") if when != "?" else "unknown"
            out = INBOX / f"{day}-{uid:05d}.md"
            body = [
                f"# {subject}", "",
                f"- 发件人: {sender}", f"- 时间: {when}", f"- UID: {uid}", "",
                "---", "", _body_text(msg).strip(), "",
            ]
            if files:
                body += ["## 附件", ""] + [f"- {f}" for f in files] + [""]
            out.write_text("\n".join(body), encoding="utf-8")
            print(f"#{uid}  {when}  {subject}  → {out.relative_to(ROOT)}")
            newest = max(newest, uid)

        if not args.list and newest > last_uid:
            STATE.parent.mkdir(parents=True, exist_ok=True)
            STATE.write_text(json.dumps({"last_uid": newest}), encoding="utf-8")
        return 0
    finally:
        try:
            imap.logout()
        except imaplib.IMAP4.error:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
