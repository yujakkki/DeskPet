# AGENTS.md — 海景桌宠

> 每次会话都会被读，所以只写**约束和命令**，不写解释。深内容见 `docs/`。

## 一句话

像素风机器人桌宠 + 海景壁纸层。Python / PySide6 / ctypes 直调 Win32，不打包 exe。
入口 `start.bat` → `run.py`。

## 运行

```
.venv\Scripts\python.exe run.py            # 桌宠本体
.venv\Scripts\python.exe cli.py plan|organize|layout|status|undo
.venv\Scripts\python.exe tools\run_scene.py --minutes 0   # 海景常驻（Ctrl+C 停）
```

## 三条硬规矩

1. **一次只改一处**，改完立刻截图给用户看。一次改四样被全盘否掉过一次，没法定位。
2. **颜色只能量不能猜**：从用户给的图里逐像素统计，再写进代码注释。
3. **不要动 `.workbuddy/`**，那是项目记忆。

## 目录

| 路径 | 是什么 |
|---|---|
| `petbot/ui/` | 桌宠本体（`robot_window.py` 主窗、`animator.py` 帧动画） |
| `petbot/desktop/` | Win32：`icons.py` 读桌面图标、`wallpaper_layer.py` 壁纸层、`arrange.py` 排列 |
| `petbot/fsops/` | 文件移动 + 事务 + 撤销 |
| `petbot/overlay/field.py` | **场的唯一来源**：图标 → 离岸距离码值。所有场景几何都查它 |
| `petbot/scene/` | 海景四层：`terrain.py` 生成层、`waves.py` 岸浪、`seawaves.py` 开阔浪、`creatures.py`+`sprites.py` 活物、`decor.py` 装饰、`controller.py` 常驻服务 |
| `tools/` | `preview_*.py` 看效果、`run_scene.py` 常驻、`probe_*.py` 一次性验证；分组见 `tools/README.md`，**路径别挪** |
| `docs/阶段A–D*.md` | 每阶段的结论与踩坑记录，**改对应模块前先读** |
| `vendor/` `preview/` `state/` `logs/` `_research/` | 第三方 / 产物 / 运行态，**别读别改**（已 gitignore 或标为只读参考） |
| `MAP.md` | 分区地图：每个目录是什么、agent 该不该读。**定位先读它，别自己 ls** |

## 当前状态（2026-11-27）

- 阶段 A/B/C/D 完成：壁纸层通了、生成层、岸浪、海鸥+俯视小艇、常驻服务。
- **美术风格已定**：海面 `ocean-open-01.png`（大尺度明暗 + 分组短水纹，无长线条）；
  沙 `sand-warm-02.png`；白浪 `foam_px=12` + `shore_wobble_codes=2`。
- 下面这些**默认关闭，代码保留**，用户否过：`open_waves=0`、`decor_count=0`、
  `dome_shade=1.0`。想开先问，别直接改默认值。
- 浪：40 帧 / `fps=16` / `wave_fps=fps`（必须相等，拆开就会一格一格跳）。
- 性能：单帧 **7.7ms**，16fps ≈ **12% 单核**（开开阔浪时会到 9ms/15%）。

## 绝对不要

- 用 `rotate()` 做渐变（`expand=False` 会旋出硬折痕）。
- 用 Bayer 抖动做泡沫/浪尾（规则点阵 = 珠子/棋盘格），只能 `Image.effect_noise`。
- 关掉某个参数前不想它和谁耦合（关 `shore_wobble_codes` 会让白浪变成细白线）。
- 在 Qt 主线程直接调 `WallpaperLayer.*`（`InvalidateRect`+`UpdateWindow` 会死等）。
- 把 `time.sleep` 当精确计时（Windows 默认 15.6ms 精度，必须 `timeBeginPeriod(1)`）。
- 让脏区只覆盖新位置（移动的东西必须 **旧框 ∪ 新框**，否则拖残影）。

## 用户偏好

- 中文、短段落、关键词加粗、**禁止嵌套分点**。
- 决策点用点选弹窗，别丢文字问题让他打字。
- 解释技术先讲「对我有什么用」，别先铺概念。
- 他会指出遗漏并要求逐字比对，不要口头说「已确认」。
