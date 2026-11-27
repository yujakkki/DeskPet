# MAP — 仓库分区地图

> 给 AI agent 的**定位入口**。先读这一页，再决定读哪个文件。
> **不要靠自己 `ls` 探索**：`preview/` 有 200 张图，`vendor/` 有 1500+ 文件，扫一遍全是噪音。
> 约束与命令见 `AGENTS.md`；分阶段结论见 `docs/`。

## 分区

| 目录 | 是什么 | agent 该不该读 |
|---|---|---|
| `petbot/` | **源码**，按域分 6 个子包 | 该读，但**只读需要的那几个函数**（grep 定位再局部读） |
| `tools/` | 入口 / 预览 / 自测 / 探针脚本，共 42 个 | 按需，先看 `tools/README.md` 的分组 |
| `config/` | `settings.json`：分类规则、速度、热键、转换扇区表 | 改行为前先读 |
| `docs/` | 阶段 A–D 的结论与踩坑 | 改对应模块前读那一篇，别全读 |
| `assets/` | 美术素材（海面 / 沙 / 精灵底图） | 一般别读，23MB 二进制 |
| `vendor/` | 第三方便携程序 `Filee/`、其源码 `Filee-source/`、原始 zip | **别读**，与本项目源码无关 |
| `preview/` | 截图、GIF、对比图（产物，130MB+） | **别读**，除非用户指定某张图 |
| `state/` `logs/` | 运行态的撤销记录与日志 | **别读**，排障时才看 |
| `_research/` | 别人的参考仓库（`_research/deskland`） | **别读**，除非要找设计参考 |
| `openspec/` | **规范层**：`specs/` 是当前行为契约，`changes/` 是尚未落地的变更提案 | 改行为前读对应 spec；有新需求先开 change，别直接改代码 |
| `.workbuddy/` | 跨会话项目记忆 | 自动注入，**别手改** |

## 入口

| 命令 | 作用 |
|---|---|
| `start.bat` / `run.py` | 桌宠本体（托盘 + 机器人 + 热键） |
| `cli.py plan\|organize\|layout\|status\|undo` | 命令行整理桌面 |
| `tools/run_scene.py --minutes 0` | 海景常驻（Ctrl+C 停） |

## 数据流一句话

`DesktopIcons`（读图标坐标）→ `overlay/field.py`（图标 → 离岸距离，**场的唯一来源**）
→ `scene/*`（按码值画地形/浪/活物）→ `WallpaperLayer`（上屏）。
整理走另一条：`core/orchestrator.py` → `fsops/`（移动 + 事务 + 撤销）。

## 硬约束

全部在 `AGENTS.md` 的「绝对不要」一节。最常踩的三条：**不要 rotate 做渐变**、
**不要 Bayer 抖动做泡沫**、**不要在 Qt 主线程直接调 `WallpaperLayer.*`**。

## 2026-11-27 分区调整

`Filee/`、`Filee-source/`、`Filee-2.5.0-win-Portable.zip` 已移入 `vendor/`，
`config/settings.json` 的 `filee_dir` 改为 `vendor/Filee`（`find_cli` 按项目根解析，已验证）。
`_research/deskland` 因被进程占用暂未改名，保持原位。新增 `.gitignore` 与 git 仓库。
同日初始化 OpenSpec（`.agents/skills/`、`openspec/`），已写入 `scene-defaults` 与
`desktop-layer` 两份行为契约，`openspec validate --specs` 通过。
