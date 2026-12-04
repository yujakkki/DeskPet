# -*- coding: utf-8 -*-
"""功能监管看板：扫描源码，生成「功能看板.html」。

看板以三个主功能为骨架 —— 桌面整理 / 实时壁纸动画 / 文件转格式 ——
其余模块是它们的分支节点。每个节点按三项判定：

  1. 实现：涉及的文件是否都存在；
  2. 接入：主程序链路里是否真的调用了该符号，而不是只看文件存在；
  3. 预览：是否有可直接运行的命令。

用法（在项目根目录执行）：
    .venv\\Scripts\\python.exe tools\\status_board.py
    .venv\\Scripts\\python.exe tools\\status_board.py --open
"""
from __future__ import annotations

import argparse
import html
import re
import webbrowser
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = ".venv\\Scripts\\python.exe"


# ---------------------------------------------------------------- 数据模型
@dataclass(frozen=True)
class Node:
    name: str
    desc: str
    files: tuple[str, ...]
    wired: tuple[tuple[str, str], ...] = ()
    previews: tuple[tuple[str, str], ...] = ()
    flags: tuple[str, ...] = ()
    note: str = ""
    critical: bool = True


@dataclass(frozen=True)
class Goal:
    key: str
    name: str
    tagline: str
    nodes: tuple[Node, ...]


# ---------------------------------------------------------------- 三大主功能
GOALS: tuple[Goal, ...] = (
    Goal("tidy", "桌面整理",
         "把桌面文件按类型搬进分类夹，再把图标摆回九宫格。可中途停止，可整批撤销。",
         (
             Node("桌面图标读取",
                  "通过 Win32 读取桌面 ListView 的名字与屏幕坐标，图标缺失时降级处理。",
                  ("petbot/desktop/icons.py",),
                  (("petbot/scene/controller.py", r"DesktopIcons"),),
                  (("打印图标名与坐标", f"{PY} tools\\probe_icons.py"),)),
             Node("文件分类规则",
                  "按扩展名分到 Word / PDF / PPT / Excel / 文本 / 图片 / 压缩包等目录。",
                  ("petbot/desktop/classify.py", "config/settings.json"),
                  (("petbot/desktop/scan.py", r"from \.classify import"),),
                  (("只读列出整理计划", f"{PY} cli.py plan"),)),
             Node("整理计划生成",
                  "扫描桌面、跳过快捷方式与未知格式，产出移动清单与计划指纹。",
                  ("petbot/desktop/scan.py",),
                  (("petbot/app.py", r"\bscan\("),),
                  (("不读图标坐标，纯分类预览", f"{PY} cli.py plan --no-icons"),)),
             Node("图标九宫格归位",
                  "把分类文件夹对齐到屏幕中央九宫格，先归位再搬运。",
                  ("petbot/desktop/arrange.py", "petbot/desktop/stage.py"),
                  (("petbot/core/orchestrator.py", r"\barrange_desktop\b"),),
                  (("只归位图标，不移动文件", f"{PY} cli.py layout"),)),
             Node("走近图标演出编排",
                  "机器人走到目标、拿取、放下、返回的动作序列。",
                  ("petbot/ui/choreography.py",),
                  (("petbot/core/orchestrator.py", r"\bChoreographer\b"),),
                  (("临时目录跑完整演出链路", f"{PY} tools\\test_choreography.py"),)),
             Node("搬运调度",
                  "Orchestrator 串起走位、拾取、移动、汇报，支持中途停止。",
                  ("petbot/core/orchestrator.py",),
                  (("petbot/app.py", r"Orchestrator\("),),
                  (("假机器人 + 真坐标跑完整链路", f"{PY} tools\\test_tidy_flow.py"),)),
             Node("移动事务与日志",
                  "逐条记录 planned / done / undo_end，失败可回滚，日志落 state/。",
                  ("petbot/fsops/transaction.py", "petbot/fsops/mover.py",
                   "petbot/fsops/journal.py"),
                  (("petbot/core/orchestrator.py",
                    r"from \.\.fsops\.transaction import"),),
                  (("事务性自测（临时目录）", f"{PY} tools\\test_fsops.py"),)),
             Node("撤销上一批",
                  "按批次逆序还原已移动的文件，托盘 / 热键 / CLI 三个入口共用。",
                  ("petbot/fsops/undo.py",),
                  (("petbot/app.py", r"undo_last"),),
                  (("查看整理批次记录", f"{PY} cli.py status"),
                   ("撤销最近可撤销批次", f"{PY} cli.py undo --last"))),
             Node("中断恢复",
                  "找出 planned 但未 done 的批次，报告源文件与目标文件是否还在。",
                  ("petbot/fsops/recovery.py",),
                  (),
                  (("打印中断批次列表",
                    f'{PY} -c "from petbot.fsops.recovery import interrupted_batches; '
                    'print(interrupted_batches())"'),),
                  flags=("orphan",),
                  note="没有任何入口调用它；崩溃恢复能力还没接进托盘或 CLI。"
                       "实际 Journal 里已经存在中断批次。"),
             Node("整理预览确认弹窗",
                  "首次整理前弹出清单确认，按计划指纹去重，避免每次重复打扰。",
                  ("petbot/ui/preview_dialog.py",),
                  (("petbot/app.py", r"confirm_plan"),),
                  (("首次整理会弹确认窗", f"{PY} run.py"),)),
             Node("无头 CLI",
                  "plan / organize / undo / layout / status 五个子命令，不启动 GUI。",
                  ("cli.py",),
                  (),
                  (("只读列出整理计划", f"{PY} cli.py plan --no-icons"),
                   ("干跑整理，不真的移动", f"{PY} cli.py organize --dry-run")),
                  flags=("standalone",),
                  note="独立入口，不经过桌宠主程序。"),
         )),
    Goal("scene", "实时壁纸动画",
         "把桌面图标变成海面岛屿，浪一直在动，海鸥和小艇在上面活动。常驻不退出。",
         (
             Node("场：图标 → 离岸码值",
                  "把图标矩形换算成离岸距离场，场景里所有几何都查它，是唯一来源。",
                  ("petbot/overlay/field.py",),
                  (("petbot/scene/controller.py", r"\bfield_"),),
                  (("打印场码值", f"{PY} tools\\probe_field.py"),)),
             Node("地形生成层",
                  "在 480×270 逻辑画布上合成海面、干沙、湿沙、浅滩，再一次 4 倍放大。",
                  ("petbot/scene/terrain.py",),
                  (("petbot/scene/controller.py", r"terrain\.compose"),),
                  (("离线合成一张整屏图", f"{PY} tools\\preview_terrain.py"),)),
             Node("岸浪",
                  "40 帧 / 16fps 沿岸浪带，按场码值贴合海岸线，脏区按横条局部刷新。",
                  ("petbot/scene/waves.py",),
                  (("petbot/scene/controller.py", r"waves\.build_frames"),),
                  (("挂屏 25 秒看岸浪",
                    f"{PY} tools\\preview_waves.py --seconds 25"),)),
             Node("开阔海面浪脊",
                  "横穿海面的长浪脊，预烘 24 相位帧，运行时只做 alpha_composite。",
                  ("petbot/scene/seawaves.py",),
                  (("petbot/scene/controller.py", r"seawaves\.OpenWaves"),),
                  (("打印默认配置（当前为关闭）",
                    f'{PY} -c "import petbot.scene.seawaves as m; '
                    'print(m.SeaWaveConfig())"'),),
                  flags=("default_off",),
                  note="open_waves=0，用户否决过默认开启；想开先确认。"),
             Node("活物：海鸥 + 俯视小艇",
                  "3 只海鸥掠水、2 条俯视小艇在水道里往返，脏区取旧框 ∪ 新框。",
                  ("petbot/scene/creatures.py", "petbot/scene/sprites.py"),
                  (("petbot/scene/controller.py", r"creatures\.CreatureLayer"),),
                  (("滩岛 + 岸浪 + 活物跑 12 秒",
                    f"{PY} tools\\preview_creatures.py --seconds 12"),)),
             Node("沙滩装饰",
                  "贝壳、海星、石子、海草，只在沙上且避开水线与图标。",
                  ("petbot/scene/decor.py",),
                  (("petbot/scene/terrain.py", r"from \.decor import"),),
                  (("打印默认配置（当前为关闭）",
                    f'{PY} -c "from petbot.scene.decor import DecorConfig; '
                    'print(DecorConfig())"'),),
                  flags=("default_off",),
                  note="decor_count=0，图标保护圈调小后才落得下；开启前先确认。"),
             Node("壁纸层上屏",
                  "把 PIL 画面写进桌面 WorkerW 下的子窗口，压在图标下面，支持局部刷新。",
                  ("petbot/desktop/wallpaper_layer.py",
                   "petbot/desktop/window_host.py"),
                  (("petbot/scene/controller.py", r"WallpaperLayer\("),),
                  (("铺一张真实图片看贴合度", f"{PY} tools\\preview_sea.py"),)),
             Node("常驻场景服务",
                  "SceneRunner 自开线程组装四层，按 16fps 推壁纸层，"
                  "外部只 start / stop / rebuild。",
                  ("petbot/scene/controller.py",),
                  (("petbot/app.py", r"SceneRunner\("),),
                  (("常驻挂屏，Ctrl+C 停止",
                    f"{PY} tools\\run_scene.py --minutes 0"),)),
             Node("图标变化自动重建",
                  "每 4 秒比对图标签名，数量或坐标变了就重建地形与浪帧。",
                  ("petbot/scene/controller.py",),
                  (("petbot/scene/controller.py", r"_signature_now"),),
                  (("运行常驻场景后移动/删除桌面图标观察重建",
                    f"{PY} tools\\run_scene.py --minutes 0"),)),
             Node("旧 Qt 桌面场景窗",
                  "早期把场景画在 Qt 窗口里的方案，后被壁纸层取代，代码保留。",
                  ("petbot/ui/desktop_scene_window.py",),
                  (),
                  (),
                  flags=("legacy",),
                  note="主程序已不再引用；仅作历史参考，不要往上加功能。",
                  critical=False),
         )),
    Goal("convert", "文件转格式",
         "把文件拖到机器人身上，弹出圆环选目标格式，后台调用 Filee 转换。",
         (
             Node("格式转换圆环",
                  "彩色圆环菜单，带悬停与 PDF 二级工具菜单。",
                  ("petbot/convert/ring.py",),
                  (("petbot/app.py", r"RingMenu\("),),
                  (("离线渲染圆环 PNG", f"{PY} tools\\render_ring_preview.py"),)),
             Node("转换格式表",
                  "定义每类文件可转的目标格式、颜色与 PDF 工具预设。",
                  ("petbot/convert/categories.py",),
                  (("petbot/app.py", r"categories\.resolve"),),
                  (("无头检查圆环与格式表", f"{PY} tools\\test_convert_ring.py"),)),
             Node("Filee 桥",
                  "后台线程调用 vendor/Filee 命令行，回报进度、产物与失败原因。",
                  ("petbot/convert/bridge.py",),
                  (("petbot/app.py", r"ConvertBridge\("),),
                  (("找 CLI 并试跑一次", f"{PY} tools\\probe_filee.py"),)),
             Node("文件拖放触发转换",
                  "拖放事件落在机器人身上，交给圆环判定格式，转换期间显示进度环。",
                  ("petbot/app.py",),
                  (("petbot/app.py", r"set_drop_callback"),),
                  (("启动后把文件拖到机器人身上", f"{PY} run.py"),)),
         )),
)

# 三个功能共用的外壳；不属于任何一个主功能，单独成一条轻量分区。
CORE = Goal("core", "载体",
            "三个功能都跑在这层外壳上：机器人在哪、怎么被叫出来、脚本和数据记在哪。",
            (
                Node("像素机器人窗口",
                     "64×112 点阵机器人，无边框、不抢焦点，右键菜单与拖动换位。",
                     ("petbot/ui/robot_window.py", "petbot/ui/sprites.py"),
                     (("petbot/app.py", r"RobotWindow\("),),
                     (("走位演出，不移动任何文件",
                       f"{PY} run.py --walk-demo"),)),
                Node("帧动画与待机",
                     "idle / walk / pick / put / bump 状态机，待机帧按 idle_frame_ms 慢放。",
                     ("petbot/ui/animator.py",),
                     (("petbot/ui/robot_window.py", r"\bAnimator\b"),),
                     (("把搬运演出渲染成 GIF",
                       f"{PY} tools\\preview_gif.py --max-files 4"),)),
                Node("托盘菜单",
                     "托盘六项菜单（设置/整理/停止/撤销/壁纸/退出）；不再注册全局热键。",
                     ("petbot/ui/tray.py",),
                     (("petbot/app.py", r"TrayController\("),),
                     (("启动 2.5 秒后自动退出", f"{PY} run.py --smoke"),)),
                Node("单实例与过载提醒",
                     "Mutex 防止重复启动；周期提醒（关闭/每天/每周），不再数文件个数。",
                     ("petbot/app.py",),
                     (("petbot/app.py", r"CreateMutexW"),),
                     (("连续启动两次，第二次应静默退出", f"{PY} run.py"),)),
                Node("日志与配置",
                     "applog 按模块写 logs/；settings.json 管分类规则、速度、体型、场景开关。",
                     ("petbot/applog.py", "petbot/config.py", "config/settings.json"),
                     (("petbot/app.py", r"load_settings"),),
                     (("查看日志目录", "dir logs"),
                      ("查看当前配置", "type config\\settings.json"))),
            ))

ALL_GOALS = GOALS + (CORE,)

_READ_CACHE: dict[str, str] = {}


def _read(rel: str) -> str:
    if rel not in _READ_CACHE:
        p = ROOT / rel
        try:
            _READ_CACHE[rel] = (p.read_text(encoding="utf-8", errors="ignore")
                                if p.exists() else "")
        except OSError:
            _READ_CACHE[rel] = ""
    return _READ_CACHE[rel]


@dataclass
class NodeRow:
    node: Node
    impl: bool
    loc: int
    missing: list[str]
    wired: bool
    pct: int
    checks: tuple[bool, bool, bool]


@dataclass
class GoalRow:
    goal: Goal
    nodes: list[NodeRow]
    green: int
    total: int
    pct: int
    wired_ok: bool
    gaps: int
    offs: int


def evaluate_node(n: Node) -> NodeRow:
    missing = [p for p in n.files if not (ROOT / p).exists()]
    impl = not missing
    loc = sum(len(_read(p).splitlines()) for p in n.files if (ROOT / p).exists())
    wired = bool(n.wired) and all(bool(re.search(pat, _read(path)))
                                  for path, pat in n.wired)
    wire_ok = wired or "standalone" in n.flags
    checks = (impl, wire_ok, bool(n.previews))
    pct = round(sum(1 for c in checks if c) / 3 * 100)
    return NodeRow(n, impl, loc, missing, wired, pct, checks)


def evaluate_goal(g: Goal) -> GoalRow:
    rows = [evaluate_node(n) for n in g.nodes]
    green = sum(1 for r in rows if r.pct == 100)
    critical = [r for r in rows if r.node.critical]
    wired_ok = all(r.wired or "standalone" in r.node.flags for r in critical)
    gaps = sum(1 for r in rows if r.pct < 100)
    offs = sum(1 for r in rows if "default_off" in r.node.flags)
    total = len(rows)
    pct = round(green / total * 100) if total else 0
    return GoalRow(g, rows, green, total, pct, wired_ok, gaps, offs)


# ---------------------------------------------------------------- 视觉
CSS = """
:root{
  --bg:#08131f; --bg2:#0b1a28; --block:#0c1b29; --rule:#17303f;
  --rule-soft:#122634; --ink:#e2edf5; --dim:#8ba2b5; --faint:#7d93a6;
  --sea:#57cbb2; --sand:#dcb273; --rust:#da7351; --steel:#79a7cd;
  --mono:"Cascadia Mono",Consolas,"Courier New",monospace;
  --sans:"Microsoft YaHei","Segoe UI",system-ui,sans-serif;
}
*{box-sizing:border-box}
html{scroll-behavior:smooth;overflow-x:hidden}
body{margin:0;background:var(--bg);color:var(--ink);font:13.5px/1.65 var(--sans);
  -webkit-font-smoothing:antialiased;font-variant-numeric:tabular-nums;overflow-x:hidden}
body::before{content:"";position:fixed;inset:0;pointer-events:none;z-index:0;
  background:radial-gradient(900px 420px at 78% -8%,rgba(35,92,112,.35),transparent 62%),
             radial-gradient(700px 380px at 6% 18%,rgba(18,52,66,.28),transparent 60%)}
.wrap{position:relative;z-index:1;max-width:1080px;margin:0 auto;padding:28px 28px 90px}
::selection{background:rgba(87,203,178,.28)}
:focus-visible{outline:2px solid var(--sea);outline-offset:3px;border-radius:4px}
*::-webkit-scrollbar{width:10px;height:10px}
*::-webkit-scrollbar-track{background:#08111a}
*::-webkit-scrollbar-thumb{background:#1d3a4c;border-radius:5px;
  border:2px solid #08111a}
*::-webkit-scrollbar-thumb:hover{background:#2b5266}

/* ---- masthead ---- */
.masthead{border-bottom:1px solid var(--rule);padding-bottom:20px}
h1{margin:0;font-size:30px;line-height:1.15;letter-spacing:.6px;font-weight:700}
h1 em{font-style:normal;color:var(--sea)}
.lede{color:#a9bfd0;font-size:13.5px;margin:8px 0 0;max-width:62ch}
.meta{margin-top:12px;display:flex;flex-wrap:wrap;gap:6px 20px;
  color:var(--faint);font-size:11.5px;align-items:center}
.meta code{font-family:var(--mono);color:#9db4c6;background:#0a1622;
  border:1px solid var(--rule-soft);border-radius:4px;padding:2px 7px}

/* ---- index ---- */
.index{display:flex;flex-wrap:wrap;gap:34px;padding:12px 0 0;
  border-bottom:1px solid var(--rule-soft)}
.index a{color:var(--dim);text-decoration:none;font-size:12.5px;display:flex;
  align-items:baseline;gap:9px;padding-bottom:10px;border-bottom:2px solid transparent;
  margin-bottom:-1px;transition:color .18s,border-color .18s}
.index a b{font-weight:600;color:var(--ink)}
.index a span{font-family:var(--mono);font-size:11px;color:var(--faint)}
.index a:hover{color:var(--sea);border-color:var(--sea)}
.index a.lite b{font-weight:500;color:var(--dim)}

/* ---- filters ---- */
.filters{display:flex;flex-wrap:wrap;gap:8px;margin:12px 0 0}
.filters button{background:transparent;color:var(--dim);border:1px solid var(--rule);
  padding:6px 14px;border-radius:999px;font:12px/1.4 var(--sans);cursor:pointer;
  transition:color .15s,border-color .15s,background .15s}
.filters button:hover{color:var(--ink);border-color:#2b5266}
.filters button.on{color:var(--sea);border-color:rgba(87,203,178,.5);
  background:rgba(87,203,178,.08)}

/* ---- goal block ---- */
.goal{padding:28px 0 8px;border-bottom:1px solid var(--rule)}
.goal:last-of-type{border-bottom:0}
.goal-head{display:flex;align-items:flex-end;gap:30px;justify-content:space-between;
  flex-wrap:wrap;margin-bottom:6px}
.goal-title{min-width:280px;flex:1}
.goal h2{margin:0;font-size:25px;letter-spacing:.4px;line-height:1.2}
.goal h2 .no{font-family:var(--mono);font-size:12px;color:var(--faint);
  vertical-align:middle;margin-right:10px;letter-spacing:0}
.tagline{color:var(--dim);font-size:12.5px;margin:7px 0 0;max-width:56ch}
.gauge{display:flex;flex-direction:column;align-items:flex-end;gap:7px;
  min-width:230px}
.gauge-top{display:flex;align-items:baseline;gap:9px}
.gauge-num{font-family:var(--mono);font-size:17px;color:var(--ink)}
.gauge-num small{font-size:11px;color:var(--faint)}
.state{font-size:11px;padding:2px 9px;border-radius:3px;letter-spacing:.3px}
.state.ok{color:var(--sea);background:rgba(87,203,178,.1);
  box-shadow:inset 0 0 0 1px rgba(87,203,178,.35)}
.state.warn{color:var(--sand);background:rgba(220,178,115,.1);
  box-shadow:inset 0 0 0 1px rgba(220,178,115,.32)}
.ticks{display:flex;gap:3px;width:100%;justify-content:flex-end}
.ticks i{width:15px;height:9px;background:#132a38;border-radius:1px;
  transition:background .35s}
.ticks i.on{background:var(--sea)}
.ticks i.off{background:#3a2c1c;box-shadow:inset 0 0 0 1px rgba(220,178,115,.4)}
.ticks i.gap{background:var(--rust)}
.ticks i.dead{background:#263a49}

/* ---- column header ---- */
.cols{display:grid;grid-template-columns:14px minmax(150px,1.1fr) 96px minmax(0,1fr) 20px;
  gap:16px;padding:0 4px 5px;color:var(--faint);font-size:11px;
  border-bottom:1px solid var(--rule-soft)}
.cols-marks{letter-spacing:.2px}

/* ---- node rows ---- */
.nodes{margin-top:14px}
.node{border-top:1px solid var(--rule-soft)}
.node:first-child{border-top:0}
.node-row{display:grid;grid-template-columns:14px minmax(150px,1.1fr) 96px minmax(0,1fr) 20px;
  align-items:center;gap:16px;width:100%;background:none;border:0;padding:10px 4px;
  color:inherit;font:inherit;text-align:left;cursor:pointer;transition:background .15s}
.node-row:hover{background:#0b1b29}
.dot{width:8px;height:8px;border-radius:50%;background:var(--sea);
  box-shadow:0 0 0 3px rgba(87,203,178,.12)}
.dot.gap{background:var(--rust);box-shadow:0 0 0 3px rgba(218,115,81,.12)}
.dot.muted{background:#41566a;box-shadow:none}
.node-name{font-size:13.5px;color:var(--ink);display:flex;align-items:center;
  gap:8px;flex-wrap:wrap;min-width:0}
.mark{font-size:11px;font-family:var(--sans);letter-spacing:.2px;color:var(--faint);
  border:1px solid var(--rule);border-radius:3px;padding:0 5px;line-height:1.55}
.mark.sand{color:var(--sand);border-color:rgba(220,178,115,.4)}
.node-file{font-family:var(--mono);font-size:11px;color:var(--faint);
  min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.node-file.miss{color:var(--rust)}
.marks{display:flex;gap:4px}
.marks i{font-style:normal;font-family:var(--mono);font-size:11px;line-height:1.5;
  width:18px;text-align:center;border-radius:2px;color:#61798b}
.marks i.y{color:var(--sea)}
.marks i.n{color:var(--rust)}
.node[data-legacy="1"] .marks i{color:var(--faint)}
.chev{width:9px;height:9px;border-right:1.6px solid var(--faint);
  border-bottom:1.6px solid var(--faint);transform:rotate(45deg);transition:transform .2s;
  margin-right:4px}
.node.open .chev{transform:rotate(-135deg);border-color:var(--sea)}
.node-body{display:none;padding:0 4px 18px 30px}
.node.open .node-body{display:block;animation:slide .22s ease-out}
@keyframes slide{from{opacity:0;transform:translateY(-4px)}to{opacity:1;transform:none}}
.node-desc{color:#a4bacb;font-size:12.5px;margin:0 0 10px;max-width:70ch}
.node-state{color:var(--faint);font-size:11.5px;font-family:var(--mono);margin:0 0 9px}
.node-note{color:var(--sand);font-size:12px;margin:0 0 12px;padding:7px 11px;
  background:rgba(220,178,115,.07);border-radius:4px;max-width:70ch}
.node-note::before{content:"注意 ";font-weight:600}
.cmd{display:flex;align-items:center;gap:10px;margin-top:7px;flex-wrap:wrap}
.cmd .lbl{color:var(--faint);font-size:11px;min-width:140px}
.cmd code{flex:1;min-width:240px;background:#07121b;border:1px solid var(--rule-soft);
  border-radius:5px;padding:6px 9px;font-family:var(--mono);font-size:11px;
  color:#b9d0e2;overflow-x:auto;white-space:nowrap}
.cmd button{background:transparent;color:var(--dim);border:1px solid var(--rule);
  border-radius:5px;padding:5px 11px;font-size:11px;font-family:var(--sans);
  cursor:pointer;transition:.15s}
.cmd button:hover{color:var(--sea);border-color:var(--sea)}
.no-cmd{color:var(--faint);font-size:11.5px;font-family:var(--mono);margin:2px 0 0}

/* ---- core section ---- */
.core{padding-top:40px}
.core .goal-head{border-top:1px solid var(--rule);padding-top:34px}
.core h2{font-size:19px;color:#c7d8e5}

/* ---- footer ---- */
footer{margin-top:52px;border-top:1px solid var(--rule);padding-top:24px;
  color:var(--faint);font-size:12px}
footer b{color:var(--dim)}
footer ul{margin:10px 0 0;padding-left:18px}
footer li{margin:5px 0}
footer code{font-family:var(--mono);color:#93aabd}

@media (max-width:720px){
  .wrap{padding:26px 18px 70px}
  h1{font-size:22px}
  .lede,.meta{display:none}
  .index{flex-wrap:nowrap;gap:18px;padding-top:13px}
  .index a{white-space:nowrap;padding-bottom:10px}
  .index span{display:none}
  .filters{padding-bottom:0;margin-top:13px}
  .filters button{flex:0 0 auto;white-space:nowrap}
  .goal{padding-top:22px}
  .goal h2{font-size:21px}
  .goal-head{gap:8px;flex-direction:column;align-items:stretch}
  .goal-title{min-width:0}
  .tagline{font-size:12px;margin-top:5px;display:-webkit-box;-webkit-line-clamp:1;
    -webkit-box-orient:vertical;overflow:hidden}
  .gauge{align-items:flex-start;min-width:0}
  .ticks{justify-content:flex-start}
  .ticks i{width:12px}
  .cols{display:none}
  .node-row{grid-template-columns:12px minmax(0,1fr) 58px 20px;gap:8px}
  .marks{gap:2px}
  .node-file{display:none}
  .node-body{padding-left:24px}
}
@media (prefers-reduced-motion:reduce){
  *{animation:none!important;transition:none!important;scroll-behavior:auto!important}
}
"""

JS = """
const rows=[...document.querySelectorAll('.node')];
rows.forEach(n=>{
  const btn=n.querySelector('.node-row');
  btn.addEventListener('click',()=>{
    n.classList.toggle('open');
    btn.setAttribute('aria-expanded',n.classList.contains('open'));
  });
});
const btns=[...document.querySelectorAll('.filters button')];
const goals=[...document.querySelectorAll('.goal')];
function apply(f){
  rows.forEach(n=>{
    let show=true;
    if(f==='gap') show=n.dataset.gap==='1'&&n.dataset.legacy!=='1';
    else if(f==='off') show=n.dataset.off==='1';
    else if(f==='legacy') show=n.dataset.legacy==='1';
    n.hidden=!show;
  });
  goals.forEach(g=>{
    g.hidden=!g.querySelector('.node:not([hidden])');
  });
}
btns.forEach(b=>b.addEventListener('click',()=>{
  btns.forEach(x=>x.classList.remove('on'));
  b.classList.add('on');
  apply(b.dataset.filter);
}));
document.querySelectorAll('.cmd button').forEach(btn=>{
  btn.addEventListener('click',async e=>{
    e.stopPropagation();
    const text=btn.closest('.cmd').querySelector('code').textContent;
    try{await navigator.clipboard.writeText(text);}catch(err){}
    const old=btn.textContent;
    btn.textContent='已复制';
    setTimeout(()=>btn.textContent=old,1100);
  });
});
"""


# ---------------------------------------------------------------- 渲染
def _ticks(row: GoalRow) -> str:
    cells = []
    for r in row.nodes:
        if "default_off" in r.node.flags:
            cls = "off"
        elif r.pct == 100:
            cls = "on"
        elif "legacy" in r.node.flags:
            cls = "dead"
        else:
            cls = "gap"
        label = f"{r.node.name} {r.pct}%"
        cells.append(f'<i class="{cls}" title="{html.escape(label)}"></i>')
    return "".join(cells)


def _marks(r: NodeRow) -> str:
    labels = (("实", r.checks[0]), ("接", r.checks[1]), ("览", r.checks[2]))
    return "".join(
        f'<i class="{"y" if ok else "n"}" title="{name}{"通过" if ok else "缺失"}">'
        f'{name}</i>' for name, ok in labels)


def render_node(r: NodeRow) -> str:
    n = r.node
    gap = r.pct < 100
    muted = "legacy" in n.flags
    dot = "gap" if gap and not muted else ("muted" if muted else "")
    file_txt = n.files[0] if n.files else "—"
    if len(n.files) > 1:
        file_txt += f"  +{len(n.files) - 1}"
    miss = " miss" if r.missing else ""

    flags = []
    if "default_off" in n.flags:
        flags.append('<span class="mark sand">默认关闭</span>')
    if "legacy" in n.flags:
        flags.append('<span class="mark">已弃用</span>')
    if "standalone" in n.flags:
        flags.append('<span class="mark">独立入口</span>')

    cmds = "".join(
        '<div class="cmd">'
        f'<span class="lbl">{html.escape(label)}</span>'
        f'<code>{html.escape(cmd)}</code>'
        '<button type="button">复制</button></div>'
        for label, cmd in n.previews)
    body_cmd = cmds or '<p class="no-cmd">暂无可直接运行的预览命令</p>'
    note = (f'<p class="node-note">{html.escape(n.note)}</p>'
            if n.note else "")
    state_bits = " · ".join(
        f"{name}{'通过' if ok else '缺失'}"
        for name, ok in zip(("实现", "接入", "预览"), r.checks))

    return f"""
<div class="node" data-gap="{"1" if gap else "0"}"
 data-off="{"1" if "default_off" in n.flags else "0"}"
 data-legacy="{"1" if "legacy" in n.flags else "0"}">
  <button class="node-row" type="button" aria-expanded="false">
    <span class="dot {dot}"></span>
    <span class="node-name">{html.escape(n.name)}{"".join(flags)}</span>
    <span class="marks">{_marks(r)}</span>
    <span class="node-file{miss}">{html.escape(file_txt)}</span>
    <span class="chev"></span>
  </button>
  <div class="node-body">
    <p class="node-state">{state_bits}</p>
    <p class="node-desc">{html.escape(n.desc)}</p>
    {note}
    {body_cmd}
  </div>
</div>"""


def render_goal(row: GoalRow, index: int | None, core: bool) -> str:
    g = row.goal
    state_txt = "已接入主程序" if row.wired_ok else "有分支未接入"
    state_cls = "ok" if row.wired_ok else "warn"
    no = f'<span class="no">{index:02d}</span>' if index is not None else ""
    cls = "goal core" if core else "goal"
    return f"""
<section class="{cls}" id="{g.key}">
  <div class="goal-head">
    <div class="goal-title">
      <h2>{no}{html.escape(g.name)}</h2>
      <p class="tagline">{html.escape(g.tagline)}</p>
    </div>
    <div class="gauge">
      <div class="gauge-top">
        <span class="gauge-num">{row.green}<small> / {row.total} 全绿</small></span>
        <span class="state {state_cls}">{state_txt}</span>
      </div>
      <div class="ticks">{_ticks(row)}</div>
    </div>
  </div>
  <div class="cols" aria-hidden="true">
    <span></span><span></span>
    <span class="cols-marks">实现 · 接入 · 预览</span>
    <span>文件</span><span></span>
  </div>
  <div class="nodes">{"".join(render_node(r) for r in row.nodes)}</div>
</section>"""


def build_html(rows: list[GoalRow]) -> str:
    total_nodes = sum(r.total for r in rows)
    green = sum(r.green for r in rows)
    gaps = sum(1 for r in rows for n in r.nodes
               if n.pct < 100 and "legacy" not in n.node.flags)
    offs = sum(r.offs for r in rows)
    legacy = sum(1 for r in rows for n in r.nodes if "legacy" in n.node.flags)
    now = datetime.now().strftime("%Y-%m-%d %H:%M")

    index = "".join(
        '<a href="#{0}"{1}><b>{2}</b><span>{3}/{4}</span></a>'.format(
            r.goal.key,
            ' class="lite"' if r.goal.key == "core" else "",
            html.escape(r.goal.name), r.green, r.total)
        for r in rows)

    body = "".join(
        render_goal(r, i if i < len(GOALS) else None,
                    core=(r.goal.key == "core"))
        for i, r in enumerate(rows))

    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>海景桌宠 · 功能监管</title>
<style>{CSS}</style>
</head><body><div class="wrap">

<header class="masthead">
  <h1>海景桌宠 <em>·</em> 功能监管</h1>
  <p class="lede">三个主功能，下面挂着它们的实现分支。每个节点只看三件事：
    代码存在、主程序真的调用、能跑出效果。</p>
  <div class="meta">
    <span>扫描于 {now}</span>
    <span>{total_nodes} 个节点 · {green} 全绿 · {gaps} 有缺口</span>
    <span>{offs} 个默认关闭 · {legacy} 个已弃用</span>
    <span>刷新 <code>{PY} tools\\status_board.py --open</code></span>
  </div>
</header>

<nav class="index">{index}</nav>

<div class="filters">
  <button class="on" data-filter="all">全部 {total_nodes}</button>
  <button data-filter="gap">只看缺口 {gaps}</button>
  <button data-filter="off">默认关闭 {offs}</button>
  <button data-filter="legacy">已弃用 {legacy}</button>
</div>

<main>{body}</main>

<footer>
  <b>怎么读</b>
  <ul>
    <li>点任意节点展开说明和命令；命令都在项目根目录执行，可直接复制。</li>
    <li><b>全绿</b>：文件存在、主程序链路调用了它、并且有能跑的命令，三项都过。</li>
    <li><b>默认关闭</b>：代码和接线都在，但用户否决过默认开启，开关保持 0。</li>
    <li><b>已弃用</b>：保留的历史方案，不计入缺口筛选。</li>
    <li>主功能状态看关键节点是否都接进 <code>run.py → petbot/app.py</code> 这条链。</li>
  </ul>
  <p>页面由 <code>tools/status_board.py</code> 扫描生成，改代码后重跑即可，不要手改本页。</p>
</footer>
</div><script>{JS}</script></body></html>"""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="功能监管看板")
    ap.add_argument("--out", default=str(ROOT / "功能看板.html"))
    ap.add_argument("--open", action="store_true", help="生成后自动打开")
    args = ap.parse_args(argv)

    rows = [evaluate_goal(g) for g in ALL_GOALS]
    out = Path(args.out)
    out.write_text(build_html(rows), encoding="utf-8")

    total = sum(r.total for r in rows)
    green = sum(r.green for r in rows)
    print(f"节点 {total} 个：全绿 {green}，有缺口 {total - green}")
    for r in rows:
        print(f"  {r.goal.name:<6} {r.green:>2}/{r.total:<2} {r.pct:>3}%")
    print(f"已生成 {out}")
    if args.open:
        webbrowser.open(out.resolve().as_uri())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
