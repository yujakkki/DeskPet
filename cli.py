"""Headless CLI: plan / organize / undo / status."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from petbot.config import load_settings
from petbot.desktop.arrange import arrange_desktop
from petbot.desktop.scan import scan
from petbot.desktop.win32defs import desktop_dir
from petbot.fsops.journal import Journal
from petbot.fsops.transaction import execute_plan
from petbot.fsops.undo import batch_status, undo_batch, undo_last


def cmd_plan(settings: dict, args) -> int:
    plan = scan(settings, want_icons=not args.no_icons)
    print(f"桌面: {plan.desktop}")
    print(f"可整理 {plan.count} 项 / 不动 {len(plan.skips)} 项\n")

    grouped = plan.by_category()
    for cat, items in grouped.items():
        label = items[0].category_label
        print(f"【{label}】{len(items)} 项  →  {items[0].dst.parent}")
        for item in items:
            foot = f"icon@{item.foot}" if item.foot else "无图标坐标"
            flag = "" if item.dst.name == item.src.name else f"  (改名→{item.dst.name})"
            print(f"   {item.src.name}{flag}   [{foot}]")
        print()

    print("【留在桌面】")
    for skip in plan.skips:
        print(f"   {skip.path.name}  — {skip.reason}")
    return 0


def cmd_organize(settings: dict, args) -> int:
    plan = scan(settings)
    if not plan.count:
        print("桌面没有需要整理的文件，只做排列")
        moved = arrange_desktop(settings, plan.desktop)
        print(f"归位 {moved} 个图标" if moved else "桌面已经很整齐")
        return 0
    print(f"将整理 {plan.count} 项" + ("（干跑，不会真的移动）" if args.dry_run else ""))
    if not args.yes and not args.dry_run:
        answer = input("确认执行？输入 yes 继续: ").strip().lower()
        if answer != "yes":
            print("已取消")
            return 0
    dry = args.dry_run or settings.get("dry_run", False)
    # Same order as the animated run: tidy first, then carry.
    reserved = {m.category_label for m in plan.moves}
    arranged = 0 if dry else arrange_desktop(settings, plan.desktop, reserved)
    result = execute_plan(plan, dry_run=dry)
    if not dry:
        arranged += arrange_desktop(settings, plan.desktop)
    print(f"批次 {result['batch']}：移动 {result['moved']}，失败 {result['failed']}，"
          f"干跑跳过 {result['skipped']}，归位图标 {arranged}")
    return 0 if result["failed"] == 0 else 1


def cmd_undo(settings: dict, args) -> int:
    try:
        result = undo_last() if args.last else undo_batch(args.batch)
    except (ValueError, FileNotFoundError) as exc:
        print(f"撤销失败: {exc}")
        return 1
    print(f"批次 {result['batch']}：还原 {result['undone']}，失败 {result['failed']}")
    return 0 if result["failed"] == 0 else 1


def cmd_layout(settings: dict, args) -> int:
    moved = arrange_desktop(settings, Path(desktop_dir()))
    print(f"归位 {moved} 个图标" if moved else "桌面已经很整齐")
    return 0


def cmd_status(settings: dict, args) -> int:
    batches = batch_status(Journal())
    if not batches:
        print("暂无整理记录")
        return 0
    print(f"{'批次':<24} {'状态':<10} {'计划':>4} {'完成':>4} {'失败':>4} {'还原':>4}")
    for b in batches:
        state = ("中断" if b["interrupted"] else "完成") if b["begin"] else "?"
        if b["undone_full"]:
            state = "已撤销"
        print(f"{b['batch']:<24} {state:<10} {b['planned']:>4} {b['done']:>4} "
              f"{b['failed']:>4} {b['undone']:>4}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="DeskPet headless CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_plan = sub.add_parser("plan", help="只读预览整理计划")
    p_plan.add_argument("--no-icons", action="store_true", help="不读取图标坐标")
    p_plan.add_argument("--yes", action="store_true", help=argparse.SUPPRESS)

    p_org = sub.add_parser("organize", help="执行整理")
    p_org.add_argument("--yes", action="store_true", help="跳过确认")
    p_org.add_argument("--dry-run", action="store_true", help="只演不移动")

    p_undo = sub.add_parser("undo", help="撤销")
    p_undo.add_argument("--last", action="store_true", help="撤销最近可撤销批次")
    p_undo.add_argument("--batch", help="指定批次 ID")

    sub.add_parser("layout", help="把分类文件夹对齐到屏幕中央九宫格")
    sub.add_parser("status", help="查看整理记录")

    args = parser.parse_args(argv)
    settings = load_settings()
    handlers = {
        "plan": cmd_plan, "organize": cmd_organize, "layout": cmd_layout,
        "undo": cmd_undo, "status": cmd_status,
    }
    return handlers[args.command](settings, args)


if __name__ == "__main__":
    raise SystemExit(main())
