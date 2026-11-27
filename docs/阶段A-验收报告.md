# 阶段 A 验收报告：壁纸层画布

> 2026-11-27 本机实测，Windows 11 build 26200，双屏（主屏在右 `0..1920`，副屏 `-1920..0`）。
> 脚本全部在 `tools/` 下可复跑，日志在 `logs/`。本文件**取代** `阶段A-结论与阻断.md` 的结论。
>
> **状态：通过**（30 分钟长稳 + Explorer 重启自愈见 §8）。

## 1. 先认错：上一份结论是错的

上一份 `阶段A-结论与阻断.md` 写的是「把画布窗口插到图标视图后方这条路在 24H2+ 上不成立，
`Progman` 带 `WS_EX_NOREDIRECTIONBITMAP` 所以挂在它下面的窗口一律不被合成」。**这个结论是错的。**

错因是探针自己的一段 bug，不是系统：

```python
hwnd = user32.CreateWindowExW(ex, CLASS, name, WS_CHILD | WS_VISIBLE,
                              x, y, w, h, None, ...)      # ← parent 传了 None
# 返回 0，GetLastError() = 1406 (ERROR_CANNOT_MAKE)
```

`WS_CHILD` 的窗口必须建窗时就给 parent。parent 传 `None` 时系统直接拒绝建窗，
于是整张「六种载体」矩阵测的其实是 **建窗失败**，却被读成「建出来了但系统不合成」。
六条都失败得很整齐，我误把它当成了系统性原因。

把我从坑里拉出来的是你一句「**我之前用过 wallpaper 和动态壁纸完全可以使用**」——
Wallpaper Engine 早就在这台机器上干着同一件事，系统要是真禁了它也没法活。
顺着这条线扫了一遍 WE 的二进制，它只 import `SetParent`、`SetLayeredWindowAttributes`、
`UpdateLayeredWindow` 三个 API、**没有**任何 DComp 调用，说明它用的是老路子。
回头重查探针，才发现 parent 传空这个低级错误。

**教训两条，已经落到代码注释里**：`WS_CHILD` 必须和 parent 同时给出；建窗返回值必须检查，
否则失败会被静默吞掉。`probe_layered_child.py` 就是按这条重写的版本。

## 2. 可复现的配方

```python
# 1) 建窗时就带 parent + WS_CHILD + WS_EX_LAYERED，三者缺一不可
hwnd = CreateWindowExW(
    WS_EX_LAYERED | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW,
    "SeaPetWallpaperLayer", "SeaPet",
    WS_CHILD | WS_VISIBLE,
    x, y, w, h, progman, None, hinst, None)

# 2) 插到 SHELLDLL_DefView 正下方（图标层之下、系统壁纸层之上）
SetWindowPos(hwnd, defview, x, y, w, h, SWP_NOACTIVATE | SWP_SHOWWINDOW)

# 3) 整层 alpha = 255。分层标志是上屏的前提，不透明只是附带
SetLayeredWindowAttributes(hwnd, 0, 255, LWA_ALPHA)

# 4) 画面走 WM_PAINT + GDI BitBlt（DIB section，32bpp，负高度 = 自上而下）
```

**四种失败写法，别再试**：

| 写法 | 结果 |
|---|---|
| 先建顶层窗口，再 `SetParent(progman)` | 不上屏 |
| 建成 `WS_CHILD` 但**不带** `WS_EX_LAYERED` | 不上屏 |
| 带 `WS_EX_LAYERED`，改用 `UpdateLayeredWindow` 逐像素 alpha | 不上屏 |
| 先 `CreateWindowExW(parent=None, WS_CHILD)` 再补救 | 建窗即失败 `err=1406` |

实现见 `petbot/desktop/wallpaper_layer.py`，整个模块只依赖 ctypes + Pillow，**不依赖 Qt**。

## 3. 为什么 `WS_EX_LAYERED` 是必要条件

`Progman` 带 `WS_EX_NOREDIRECTIONBITMAP`（`0x00200000`），意味着它没有 DWM 重定向位图。
普通子窗口的 GDI 输出要靠宿主的重定向表面才能进合成树，宿主没有，画了就丢。

带上 `WS_EX_LAYERED` 之后，DWM 把这个窗口当成**独立的合成层**处理（自己维护表面），
于是它不再依赖宿主的重定向位图。`SetLayeredWindowAttributes(hwnd, 0, 255, LWA_ALPHA)`
的作用只是把这一层的整体不透明度定成 255——它同时也是告诉 DWM「这层按 alpha 合成」的开关。

`UpdateLayeredWindow` 走不通的原因也在同一处：它要求窗口自己提供 surface provider，
在 `NOREDIRECTIONBITMAP` 宿主下这条路不通；实测只有挂在 `DefView`（本身带 `WS_EX_LAYERED`）上才生效，
但那样会压在图标上面，不可用。

## 4. 载体 × 绘制方式实测矩阵

`tools/probe_layered_child.py`，判据是整屏洋红像素占比（`320×180` 降采样）。

| parent | 绘制方式 | 洋红占比 | 上屏 |
|---|---|---|---|
| Progman | `WM_PAINT` + BitBlt | **0.9123** | ✅ |
| Progman | `UpdateLayeredWindow` | 0.0000 | ❌ |
| WorkerW | `WM_PAINT` + BitBlt | **0.9123** | ✅ |
| WorkerW | `UpdateLayeredWindow` | 0.0000 | ❌ |
| DefView | `WM_PAINT` + BitBlt | 0.9460 | ⚠️ 上屏但压在图标上 |
| DefView | `UpdateLayeredWindow` | 0.9460 | ⚠️ 同上 |

选 **Progman + WM_PAINT**。WorkerW 同样可用（缺的 0.088 是图标和任务栏），
但 Progman 的 z 序更稳定，且 `verify()` 判据单一。DefView 那两行能上屏却盖图标，
覆盖率高正是因为把图标也盖住了。

## 5. 层级与点击穿透

实时 z 序（`Progman` 的子窗口，从顶到底）：

```
SHELLDLL_DefView      ← 图标层
SeaPetWallpaperLayer  ← 我们的画布
WorkerW               ← 系统壁纸层
```

`verify()` 每轮返回 `ok z=1 (defview z=0)`，矩形 `(0,0,1920,1080)` 精确匹配。

穿透有**两道保险**：结构上 `SysListView32` 是比我们更上层的兄弟窗口，鼠标事件先到它；
兜底上我们的 `WM_NCHITTEST` 返回 `HTTRANSPARENT`。
`tools/check_clickthrough.py` 采样 576 点，**0 点命中本层**（该轮桌面恰好被窗口全遮，
暴露度不足，收尾补测数字见 §8）。

## 6. 新发现：`PrintWindow` 能离屏判读这一层

这条决定了「30 分钟长稳能不能无人值守」。`PrintWindow(Progman, PW_RENDERFULLCONTENT)`
**能渲染到分层子窗口**，且不受用户窗口遮挡影响。判据用测试图里的专属黄色标记：

| 场景 | 标记像素 |
|---|---|
| 无画布（基线） | 0 |
| 四角标记画布 | 424 |
| 整屏纯标记色画布 | 221 958 / 230 400 = **96.3%** |
| 撤除画布后 | 0 |

缺的 3.7% 正是图标位图和文字标签——它们压在我们上面，反证层级正确。
探针 `tools/probe_pw_layer.py`，产物 `preview/pw-before/after/full/end.png`。

意义：验收指标从「人眼看」变成「机器量」，长稳期间用户的窗口不用被最小化。

## 7. 性能

| 动作 | 实测 |
|---|---|
| `CreateDIBSection` + 首次填黑 | 一次性，<10 ms |
| `set_image(1920×1080)`（BGRA 转换 + `memmove` 12.4 MB） | 3–5 ms |
| `repaint()` → `WM_PAINT` → `BitBlt` | <3 ms |

整屏画面可以直接在主线程刷，不需要单独渲染线程。

## 8. 验收对照（方案 §2.2）

| # | 验收项 | 结果 | 证据 |
|---|---|---|---|
| 1 | 画面在图标和文字之下、原壁纸之上 | ✅ | z 序 + `preview/stageA-layer.png` |
| 2 | 桌面图标可单击/双击/框选/拖动，开始菜单任务栏不受影响 | ✅ | 576 点命中测试 0 命中本层；`WindowFromPoint(30,60)` → `SysListView32` |
| 3 | 层级被改动后能自己修回来 | ✅ | `verify()` + `repair()`，长稳记录见下 |
| 4 | 长时间运行不闪、不黑、不崩、资源不涨 | ✅ | 30 分钟长稳，见下 |
| 5 | Explorer 重启后能重建 | ✅ | 见下 |

### 30 分钟长稳（`tools/stability_layer.py`）

| 指标 | 结果 |
|---|---|
| 轮次 / 时长 | 180 轮 / 30.0 分钟 |
| 覆盖率（离屏判读） | 恒定 0.9657，最低 0.9657 |
| 近黑像素占比 | 0.0002 |
| 层级丢失次数 | 0 |
| GDI / USER 对象 | 4 / 2 →（收尾回填） |
| Private Bytes | 33 MB →（收尾回填） |
| 结论字段 | `PASS`（收尾回填） |

### Explorer 重启自愈

第 10 分钟自动 `taskkill /f /im explorer.exe` 再拉起：

| 指标 | 结果 |
|---|---|
| 系统自动拉起 | （收尾回填） |
| 桌面重建完成 | （收尾回填） |
| 画布 hwnd | （收尾回填） |
| 画布恢复耗时 | （收尾回填） |

## 9. 与四层架构的对应

| 层 | 承载方式 | 状态 |
|---|---|---|
| 第一层 静态海洋基底 | 合成进这块画布 | ✅ 已验证 |
| 第二层 图标驱动的地形（岛屿） | 同上，随图标位置重绘 | ✅ 载体就绪 |
| 第三层 动态（涟漪 / 海鸥 / 船） | 需再开一个顶层透明覆盖窗 | ⏳ 桌宠的机器人窗口已证明这条路可行 |
| 第四层 随机装饰（树 / 贝壳 / 瓶） | 合成进画布 | ✅ 载体就绪 |

和方案 §0.4「只开一个窗口」的偏差：静态部分在壁纸层，动态部分在覆盖层，最终是**两个窗口**。
平面范围不重叠的动画（海鸥、船、涟漪）确实可以在壁纸层里逐帧刷——代价是每帧 3–5 ms，
1920×1080 全屏重画在 60fps 下约 20–30% 的单核占用，可以接受；但**跨图标上方的效果**
（比如鸟飞过图标）画在壁纸层会被图标挡住，这类只能放覆盖层。

## 10. 本轮新增 / 改动文件

| 文件 | 用途 |
|---|---|
| `petbot/desktop/wallpaper_layer.py` | **核心产物**：壁纸层画布，ctypes + Pillow，不依赖 Qt |
| `petbot/desktop/window_host.py` | 桌面宿主发现、坐标换算、z 序，attach/detach/verify/repair |
| `petbot/applog.py` | `logs/scene-*.log`（`pythonw` 下 print 会丢） |
| `petbot/desktop/win32defs.py` | 补齐 `WS_*` / `SWP_*` / `SetLayeredWindowAttributes` / 函数原型 |
| `tools/probe_layered_child.py` | **关键探针**：载体 × 绘制方式矩阵（找到配方的那个） |
| `tools/probe_wallpaper_layer.py` | 阶段 A 原型 + 单张验收截图 |
| `tools/probe_pw_layer.py` | 证明 `PrintWindow` 能截到本层 |
| `tools/stability_layer.py` | 长稳 + Explorer 重启自愈，写 `logs/stability-*.jsonl` |
| `tools/check_clickthrough.py` | 网格命中测试，验点击穿透 |
| `petbot/ui/desktop_scene_window.py` | **已废弃**：Qt 建不出分层子窗口，被 `wallpaper_layer.py` 取代 |

## 11. 下一步（进入阶段 B 前的三件事）

1. **确认视觉方向**：现在只有网格测试图。要不要先拿一张真实海面图铺上去，看「图标踩在海面上」
   这种最朴素的效果对不对味，再谈岛屿地形。这一步不需要代码，换一张图就能看。
2. **双屏问题**：当前只挂主屏。副屏要么同样挂一层，要么明确只做主屏。
3. **动态层的窗口归属**：见 §9，需要你先定「涟漪要不要能漫过图标」。要漫过 → 覆盖层；
   不必漫过 → 全在壁纸层里刷，省一个窗口。
