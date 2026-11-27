# 阶段 A 审计记录

> 依据：`docs/海景桌宠-全流程实施方案.md` 第 1.2 节
> 采集时间：2026-11-27 12:18（本机实测，非估算）
> 采集脚本：`tools/probe_desktop_host.py`

## 1. 启动入口与窗口创建

| 项 | 现状 |
|---|---|
| 入口 | `run.py` → `petbot.app.main()`；`start.bat` 用 `.venv\Scripts\pythonw.exe run.py` |
| 单例 | `kernel32.CreateMutexW(None, True, "DeskPet_SingleInstance_v1")`，`ERROR_ALREADY_EXISTS(183)` 时静默退出 |
| DPI | `set_dpi_awareness()` = `SetProcessDpiAwarenessContext(PER_MONITOR_AWARE_V2)`，在 `QApplication` 之前调用 |
| 现有窗口 | 只有一个 `RobotWindow(QWidget)`，顶层、`FramelessWindowHint\|WindowStaysOnTopHint\|Tool\|WindowDoesNotAcceptFocus`，`WA_TranslucentBackground`，并靠 `SetWindowLongPtrW` 补 `WS_EX_NOACTIVATE\|WS_EX_TOOLWINDOW` |
| 窗口层级 | **全部顶层**，没有任何窗口挂进 Explorer 窗口树。`window_host` 是全新能力，无历史包袱。 |

**结论：现有代码里没有可复用的宿主逻辑，`window_host.py` 从零写；但 `RobotWindow._keep_no_activate()` 已经演示了“Qt 建窗 + ctypes 改扩展样式”的可行模式，照这个模式做。**

## 2. 桌面窗口树（本机实测）

```
Progman                 hwnd=0x2025E  pid=4576(explorer)  rect=(-1920,0,1920,1080)
  ├─[0] SHELLDLL_DefView     ex=0x00080000  ← WS_EX_LAYERED = True
  │      └─ SysListView32      FolderView，同时是 DefView 的子窗口和 Progman 的“孙子”
  └─[1] WorkerW              ex=0          ← 系统壁纸层，非 layered
```

关键事实：

- **Progman 覆盖整个虚拟桌面**，`rect.left = -1920`，client(0,0) 并不在屏幕 (0,0)。
- **主屏在右**（0..1920），副屏在左（-1920..0）。和项目记忆一致。
- Win11 24H2+ 结构确认：**`SHELLDLL_DefView` 带 `WS_EX_LAYERED`**，图标层与壁纸层已经拆成 Progman 的两个兄弟子窗口。
- **插入点明确**：`SetWindowPos(hwnd, hWndInsertAfter=DefView, ...)` 即插到 DefView 正下方、WorkerW 正上方。这正是 Deskland 的配方，也是本方案的唯一目标位置。
- `HeyboxWallpaper` **当前未运行**（进程列表无 heybox/wallpaper/lively），Progman 下也没有 `HeyboxWallpaperSurface`。阶段 A 验收条件满足，但启动时必须检测并提示。

## 3. 图标矩形坐标系

`DesktopIcons.rect()` 走 `LVM_GETITEMRECT(LVIR_BOUNDS)` + **`ClientToScreen`**，返回**物理屏幕坐标**，且副屏为负 X。

`DesktopIcons.set_position()` 反向走 `ScreenToClient` 再打包进 `LVM_SETITEMPOSITION`，入参同样是屏幕坐标。

**结论：图标链路全程用屏幕坐标，`window_host` 也必须接受屏幕矩形再自己转父窗口客户区坐标。两者不要混。**

## 4. `field.py` 的真实 API 与坐标系（重要更正）

```python
FieldConfig(step=3, sigma=70.0, shore_pad=30.0, warp=7.0,
            inset_x=0, inset_y=0, s_min=-130.0, s_max=380.0)

build_field(rects, size, cfg) -> Field
    rects: [(left, top, right, bottom)]   size: (w, h) 画布像素
Field.img        L 模式，尺寸 (w//step+2, h//step+2)
Field.code_at(x, y) -> 0..255
Field.distance_at(x, y) -> float   # s < 0 陆地，s > 0 水域，单位 px
FieldConfig.code_to_s(c) / s_to_code(s)
FieldConfig.shore_code  # s=0 对应的码值
```

**文档第 3.2 节写“`distance_at` 负值为陆地、正值为水域”，与代码一致，已核对。**

**但坐标约定与 docstring 不符，必须记下来：** `build_field` 的 docstring 写“rects 是屏幕坐标”，实现却是 `bx = (left+right)/2/step` 直接当网格下标用。也就是说 **rects 必须是“画布局部坐标”**；只有当画布原点恰好等于屏幕原点（主屏单屏、窗口在 (0,0)）时，两者才碰巧相等。

→ 阶段 B 起，**调用方必须先做 `screen → canvas-local` 换算**，绝不能把负 X 的副屏矩形直接喂进去。docstring 待改。

其他现状：

- `build_field` 在 `return` 之后有 **6 行不可达死代码**（第 254–255 行），阶段 B 顺手删。
- 没有海岸采样接口（法线/切线）。阶段 C 补。
- 没有遮罩接口，但 `_band_mask(fld, lo, hi)` 已经是“码值区间 → 二值掩膜”，可直接升级成公开 API，无需新算法。
- `render_overlay` 引用了文件后部才定义的 `render_pixel` —— 运行期可用，不是 bug。

## 5. 日志现状

| 位置 | 内容 |
|---|---|
| `logs/moves-YYYYMMDD.jsonl` | 只有**文件搬运流水**（每行一个 move 事件） |
| `state/icon-snapshot.json`、`state/undo/`、`state/backup/` | 状态与回滚数据 |
| 无 | **没有进程级日志**。打印都走 `print()`，在 `pythonw.exe` 下丢弃 |

→ 阶段 A 需要新增 `logs/scene-YYYYMMDD.log`，否则“30 分钟稳定性”和“卡顿发生在哪一层”都无法取证。

## 6. 可直接复用 / 需新增

| 模块 | 处置 |
|---|---|
| `petbot/desktop/icons.py` | **原样复用**。读取、`set_position`、`freeze_paint/thaw_paint`、`pitch/grid_origin` 都已实测可用。 |
| `petbot/desktop/win32defs.py` | 复用。需补：`SetParent`、`SetWindowPos`、`ShowWindow`、`GetAncestor`、`SetWinEventHook`/`UnhookWinEvent`、`WS_CHILD/WS_POPUP/WS_EX_LAYERED`、`SWP_*`、`HWND_TOP/BOTTOM` 常量。 |
| `petbot/overlay/field.py` | 复用为唯一地形源。阶段 B 修 docstring + 删死代码 + 补遮罩/海岸接口。 |
| `petbot/desktop/arrange.py` | 不动。阶段 F 再加批次通知。 |
| `petbot/core/orchestrator.py` | 不动。阶段 F 再加批次通知。 |
| `petbot/ui/robot_window.py` | 不动。阶段 G 才接。 |
| `tools/probe_field.py` / `probe_overlay.py` / `probe_sandpad.py` | 保留为离线测试台。 |
| `petbot/desktop/window_host.py` | **新增**（阶段 A）。 |
| `petbot/ui/desktop_scene_window.py` | **新增**（阶段 A，纯色原型）。 |
| `tools/probe_desktop_host.py` | **新增**（阶段 A，已验证可用）。 |

## 7. 阶段 A 的三个未定项（要靠实测回答）

1. **普通子窗口能不能在 Progman 里画出来。** Deskland 注释说“不加 `WS_EX_LAYERED` 就是全黑”，但那是它自己的 WebView2 场景。本方案用 Qt 软件绘制，先试非 layered；全黑再开 layered。
2. **Qt 窗口 `show()` 之后 `SetParent` 会不会被 Qt 的事件循环改回去。** 若会，需要在 `attach()` 之后补一次 `SetWindowPos`，或用 `WA_DontShowOnScreen` 之类的规避。
3. **Explorer 重启（`taskkill /f /im explorer.exe`）后 Progman 句柄全变。** 需要能检测并重挂；也顺手验证“壁纸层窗口消失后会不会留下黑块”。

## 8. 禁止事项（照抄文档）

不重写图标读取；不每帧重建场；不改成 WebView/WebGL；不复制 Deskland 源码；不安装 NumPy。
