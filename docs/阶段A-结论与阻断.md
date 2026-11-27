# 阶段 A 中间结论：桌面壁纸层窗口被系统堵死 —— **已作废**

> ## ⚠️ 本文件结论错误，勿引用
>
> 2026-11-27 12:50 更正：本文第 1 节的结论「24H2+ 上挂 Progman 子窗口不上屏」
> **是错的**，已被实测推翻。正确配方（创建时带 parent + `WS_CHILD` + `WS_EX_LAYERED`）
> 能把画布稳定插到图标层下方，见 **`docs/阶段A-验收报告.md`**。
>
> 错因：本轮的探针在 `CreateWindowExW(..., parent=None, WS_CHILD, ...)` 上建窗，
> 系统返回 `NULL` + `err=1406`，整张矩阵测的是「建窗失败」而不是「不被合成」。
> 下文 §2.2 的六条「失败」全部作废；§3 的系统壁纸路线本身数据仍然有效，
> 但不再是唯一选择。**保留本文件只为记录负面实验过程与那组误判。**

> 2026-11-27 12:20–12:45 本机实测，Windows 11 build 26200，双屏（主屏在右 0..1920）。
> 所有数字都是实测，不是估算。探针脚本全部留在 `tools/` 下可复跑。

## 1. 结论先说（**此结论已作废**）

**方案第 0 节选定的“把画布窗口插到 Explorer 图标视图后方”这条路，在 24H2+ 上不成立。**

不是代码写错了，是系统这一层不再接受：**`Progman` 带 `WS_EX_NOREDIRECTIONBITMAP`，它没有重定向表面**。
挂在它下面的任何窗口——GDI 子窗口、Qt 子窗口、带 `WS_EX_LAYERED` 的子窗口、`UpdateLayeredWindow`
的分层子窗口——都不会进入桌面合成树，屏幕上什么也看不到。

按方案 §2.2 的 Go / No-Go：**阶段 A 未通过**。按 §12.6，我没有自行改成覆盖层，把证据列在下面。

## 2. 硬证据

### 2.1 桌面窗口树（实测）

```
Progman              ex=0x00200080  ← 关键：0x00200000 = WS_EX_NOREDIRECTIONBITMAP
  ├─[0] SHELLDLL_DefView   ex=0x00080000  ← WS_EX_LAYERED
  │      └─ SysListView32  （图标由它绘制）
  └─[1] WorkerW            ex=0
```

`Progman` 的客户区是 (0,0,3840,1080)，窗口矩形是 (-1920,0,1920,1080)。
`ScreenToClient(Progman, 0,0) = (1920, 0)` —— 坐标换算是对的，挂载本身也成功：
`SetParent` 成功、`SetWindowPos(insertAfter=DefView)` 成功、`verify()` 返回
`ok z=1 (defview z=0) rect=(0,0,1920,1080)`。**层级完全正确，就是不出像素。**

### 2.2 六种载体，全部失败

| # | 载体 | 窗口自身上有内容 | 屏幕上出现 | 结论 |
|---|---|---|---|---|
| 1 | Qt 子窗口挂 Progman（普通） | — | 0.0000 | 不可用 |
| 2 | Qt 子窗口 + `RedrawWindow` 强制重绘 | paintEvent 被调 2 次 | 0.0000 | 不可用 |
| 3 | Qt 子窗口 + `WS_EX_LAYERED` + `SetLayeredWindowAttributes(255)` | 表面全黑 | 0.0000 | 不可用 |
| 4 | 原生 Win32 `WS_CHILD` 挂 Progman + `WM_PAINT` 填洋红 | — | 0.0000 | 不可用 |
| 5 | 原生 Win32 `WS_CHILD` 挂 WorkerW + `WM_PAINT` | 表面是壁纸色（没画进去） | 0.0000 | 不可用 |
| 6 | 顶层 + `WS_EX_LAYERED` + `UpdateLayeredWindow`（32bpp 预乘洋红） | ULW 返回 1 | 0.0000 | 不可用 |

补充两组：

- **挂 DefView（默认 z）**：能上屏，但整屏粉色盖住图标，且只有约 30% 不透明度（DefView 的分层 alpha 会被乘进去）。
- **挂 DefView 且插到 `SysListView32` 下方**：图标恢复正常，但我们那层完全看不见（0.0000）。

也就是说：DefView **之上**能画但挡图标，DefView **之下**看不见。中间没有位置。

### 2.3 这也能解释 Deskland 为什么“挂载成功却不显示”

Deskland 日志写的是 `已挂载（24H2+：Progman 的分层子窗口，位于图标层之下）`，
我们之前抓屏也确实从没看到它画出来的海滩——当时以为是崩溃，现在看是同一个原因：
**挂载成功、层级正确、合成丢弃**。它的 24H2 分支在这台机器上是失效的。

## 3. 一条已验证可行的替代载体

把**静态画面直接设为系统壁纸**。图标天然在壁纸之上，层级问题从根上消失。

实测数据：

| 指标 | 实测 |
|---|---|
| `SystemParametersInfo(SPI_SETDESKWALLPAPER)` 调用耗时 | 156 ms（含 `SPIF_SENDCHANGE`） |
| 画面生效时间 | **≤ 51 ms，无明显淡入**（50ms 采样第 1 次就已全覆盖） |
| 屏幕覆盖率 | 91.25%（其余是图标和任务栏，说明图标确实在上面） |
| 还原原壁纸 | 成功，`F:\仓库\壁纸\1678011145-MB-Mon-25_Monet_Antibes-das-Fort_1.jpg` |

**“生效 ≤51ms”这条最关键**：说明换壁纸几乎是无缝的，不像传统认知那样有一秒淡入。
这意味着它甚至可以跟着搬运过程每秒更新几次，而不只是“整理完刷一次”。

## 4. 它和四层架构的对应关系

| 用户设计的层 | 落到哪 | 是否成立 |
|---|---|---|
| 第一层 静态海洋基底 | 合成进壁纸 | ✅ 完全成立 |
| 第二层 图标驱动的地形（岛屿） | 合成进壁纸 | ✅ 完全成立，图标就在岛上 |
| 第三层 动态（涟漪/海鸥/船） | 顶层透明覆盖窗 | ✅ 桌宠已经证明这条路可行 |
| 第四层 随机装饰（树/贝壳/瓶） | 合成进壁纸 | ✅ 成立 |

唯一和原方案的偏差：**不再有“壁纸层窗口”这个东西**，静态部分变成一张图，动态部分变成覆盖窗。
架构从“两个窗口上下叠”变成“一张壁纸 + 一个覆盖窗”。

## 5. 代价（必须提前认）

1. **换壁纸是全局动作**。要备份用户原壁纸，退出时还原；用户自己换壁纸、或第三方壁纸软件（小黑盒 `HeyboxWallpaper`）启动时会把我们覆盖掉，需要检测并提示/重设。
2. **每次布局变化要重写整张图**。1920×1080 合成 + 编码 + 系统调用，估计 100–250ms，需要实测。放后台线程，不阻塞动画。
3. **双屏要每屏各设一张**（`IDesktopWallpaper` 支持 per-monitor），不能拉伸。
4. **动态层在图标上方**。海鸥飞过图标上方是对的；岛屿边缘的涟漪理论上可能被图标挡住一角，实测再看。

## 6. 另一条路：DirectComposition

微软在 24H2 之后把桌面背景改成了 DComp 视觉树，壁纸引擎（含 Wallpaper Engine 新版）改用
`IDCompositionDesktopDevice::CreateTargetForHwnd(Progman, ...)` 把自己的交换链塞进桌面视觉树。
这是唯一还能做出“真·壁纸层窗口”的官方路径。

代价：Python 里要手写 COM 虚表调用 + D3D11 设备 + DXGI 交换链，约 400–600 行，且无法保证一次成功。
项目当前没有任何 DirectX 依赖，这是纯新增的一整套技术栈。

## 7. 建议

先走第 3 节的系统壁纸路线把画面做出来——它直接满足“图标踩在沙岛上”这个视觉核心，
而且今天就能看到真实效果。等画面定型、确认这就是想要的东西，再决定要不要为“整屏动画壁纸”
付 DComp 的代价。

如果以后确实要 DComp，那一层可以独立替换：`StaticScene → 壁纸` 换成 `StaticScene → DComp surface`，
上层逻辑不变。

## 8. 附：本轮新增文件

| 文件 | 用途 |
|---|---|
| `petbot/desktop/window_host.py` | 桌面窗口宿主（挂载/守层级/卸下）。**宿主逻辑本身是对的，随时可复用到 DComp 方案** |
| `petbot/ui/desktop_scene_window.py` | 纯色画布 + `SceneLayer`（守层级、Explorer 重启检测） |
| `petbot/applog.py` | `logs/scene-YYYYMMDD.log` |
| `tools/probe_desktop_host.py` | 窗口树 / Z 序 / 壁纸宿主诊断 |
| `tools/probe_scene_layer.py` | 阶段 A 原型（`--check` 只读诊断） |
| `tools/probe_paint_modes.py` | Qt 四种绘制模式对照 |
| `tools/probe_raw_child.py` | 原生子窗口对照 |
| `tools/probe_carrier.py` | Progman / WorkerW / 分层窗口 三载体对照 |
| `tools/probe_workerw.py` | WorkerW / DefView 子窗口上屏测试 |
| `tools/probe_defview_below.py` | 插到 ListView 下方的测试 |
| `tools/probe_wallpaper.py` | 系统壁纸路线验证（含还原） |
| `tools/shot_desktop.py` | 让开遮挡窗口后真实抓屏 |
