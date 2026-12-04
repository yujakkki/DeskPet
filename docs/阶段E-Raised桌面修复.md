# 阶段 E：Raised Desktop 壁纸层修复（2026-11-28）

> 结论先行：**不是渲染技术的问题，也不是"24H2 上墙纸层窗口不存在"**。
> 是 Raised Desktop 的**前置条件没满足** + **插入位置被 WorkerW 挤掉** + **Explorer 重启后线程自己死了**。
> 三层原因叠在一起，表现为"挂载成功、层级正确、屏幕零像素"。

## 1. 实测环境

| 项 | 值 |
|---|---|
| 系统 | Windows 10 Pro 产品名 / 内核 **10.0.26200.9974**（25H2） |
| Progman | 0x40522，style `0x96000000`，exstyle **`0x00200080` = TOOLWINDOW \| NOREDIRECTIONBITMAP** |
| Progman 矩形 | (-1920, 0, 1920, 1080)，客户区 3840×1080（双屏，主屏在右） |
| DefView | 0x20534，父 = Progman，exstyle `0x00080000` **LAYERED**，alpha=255，flags=0x2(LWA_ALPHA) |
| ListView | 0x20526，父 = DefView（图标由它画） |

判定：**RAISED DESKTOP**（Progman 无重定向表面 + DefView 直挂 Progman）。不靠版本号。

## 2. 真正的根因（三个，缺一不可）

### 2.1 没有 WorkerW，Progman 就把壁纸画在自己身上

修复前 Progman 的子窗口只有两个：

```
Progman 0x40522
  ├─[z0] SHELLDLL_DefView       ← 图标层（不透明，壁纸内联在它自己身上）
  └─[z1] SeaPetWallpaperLayer   ← 我们，挂载成功、层级正确、0 像素可见
```

全局扫到 21 个顶层 WorkerW，全是 136×39 的隐形助手窗（DeskBox / RuntimeBroker /
PMBVolumeWatcher 等），**没有一个承载壁纸**，也都不是 Progman 的子窗口。
所以"找不到 WorkerW"是真的没有，不是查找方法错。

微软对 24H2 的说明原文：桌面升起（raised）时，资源管理器会在 DefView 下方建一个
WorkerW 子窗口承载壁纸，并且 **DefView 会变成几乎全透明**。反过来说：
**WorkerW 不存在时，DefView 就是不透明的，它自己画壁纸**，任何插在它下面的窗口
都被整块遮死。这与"挂载成功、verify 通过、屏幕上什么都没有"完全吻合。

### 2.2 0x052C 现在建的是 Progman 的子窗口，不是顶层窗口

实测（本机 build 26200）：

```
调用前 Progman 子窗口：['SHELLDLL_DefView', 'SeaPetWallpaperLayer']
SendMessageTimeout(0x052C, wparam=0x0, lparam=0x0) → 返回=1  耗时 55.3ms
调用后 Progman 子窗口：['SHELLDLL_DefView', 'WorkerW:0xE0278', 'SeaPetWallpaperLayer']
顶层 WorkerW 数量：21 → 21（一个没多）
```

**顶层 WorkerW 数量没变**，所以按旧办法 `FindWindowEx(None, None, "WorkerW")`
永远找不到它 —— 但系统其实是有的。这就是之前反复失败的核心误判。

副作用：WorkerW 是插在 DefView 后面的，**我们会被挤到它下面**（z1 → z2），
于是"刚建好就看不见"。

### 2.3 Explorer 重启后，场景线程直接退出

旧代码把整个循环包在一个 try 里，任何 `DesktopUnavailable`（Progman 正在重建）
都会走 finally → `已撤除` → 线程结束、永不再来。实测 taskkill explorer 之后
海景从此消失，不是"没重挂"，是**线程已经没了**。

## 3. 插入位置的硬结论

| 我们的层在 z 序 | 结果 |
|---|---|
| DefView 之上 | 盖住图标（禁止） |
| **DefView 正下方（WorkerW 之上）** | **图标在画面之上，正常显示、可点击** |
| WorkerW 之下 | 被系统壁纸整块盖死，0 像素 |
| 没有 WorkerW（只有 DefView） | Progman 自己画壁纸盖死，0 像素 |

A/B 像素实测（`tools/probe_raised_visible.py`）：
A 在 WorkerW 之下 → 主色是壁纸灰；B 移到 DefView 正下方 → 像素差异 **47.9%**，
主色立刻变成海面绿 `(79,187,161) / (119,201,174)`。

## 4. 渲染后端验证（第三阶段）

`tools/probe_min_render.py`：纯原生窗口，不碰 Qt / Pillow / 现有 WallpaperLayer。
自建 `WS_CHILD | WS_EX_LAYERED` 子窗口挂 Progman，`WM_PAINT` 里 GDI 填洋红。

- 首次跑 **FAIL**：`WM_PAINT 次数=0` —— 因为脚本没有消息循环。补 `UpdateWindow`
  强制送一次 paint 后 **PASS 96.7%（洋红命中 145/150 点）**。
- 结论：**当前后端 = GDI DIB + `SetLayeredWindowAttributes(alpha=255)` 的分层子窗口，
  在 Raised Desktop 上可以正常上屏**，不需要 DirectComposition。
  DComp（`IDCompositionDesktopDevice::CreateTargetForHwnd`）只在需要逐像素 alpha
  或 GDI 路径再次被系统收紧时才需要，本次未采用。

## 5. 改动清单

| 文件 | 改动 |
|---|---|
| `petbot/desktop/window_host.py` | 新增 `WS_EX_NOREDIRECTIONBITMAP` / `detect_raised()` / `ensure_wallpaper_host()`；`DesktopLayers` 增加 `raised`、`insert_after`；`find_desktop_layers` 填 raised；attach / verify / repair 都按 Raised 分支校验"必须在 WorkerW 之上" |
| `petbot/desktop/wallpaper_layer.py` | `create()` 先 `ensure_wallpaper_host` 再建窗（并刷新快照让日志说真话）；新增 `generation` 计数；`verify()` 增加"缺 WorkerW / 被壁纸盖住"判定；`repair()` 先补 WorkerW 再抢回位置 |
| `petbot/scene/controller.py` | `_run` 拆成外层重试壳 + `_run_once`：任何异常 2 秒后重建，不再让线程死掉；`_reset_for_rebuild()` 清缓存；看门狗每 2 秒 `verify()→repair()`，层重建后 `_prev_small=None` 强制整帧重推 |
| `tools/probe_raised_desktop.py` | 新增：完整窗口树诊断 + 0x052C 独立测试（含前后树快照、自动还原壁纸） |
| `tools/probe_raised_zorder.py` | 新增：Z 序报告 + 屏幕取样 + 手动调序 |
| `tools/probe_raised_visible.py` | 新增：Win+D 进桌面做 A/B 像素比对，自动判定可见性 |
| `tools/probe_min_render.py` | 新增：最小原生渲染验证（洋红纯色，自动 Win+D 采样判定 PASS/FAIL） |

**没有改**：场景渲染（`terrain/waves/seawaves/creatures/decor`）、桌面图标逻辑、桌宠窗口。

## 6. 验收结果

| # | 验收项 | 结果 | 证据 |
|---|---|---|---|
| 1 | 壁纸在图标下方显示 | ✅ | `.screenshots/accept-final2.png` |
| 2 | 图标完整显示且可点击 | ✅ | `check_clickthrough.py`：576 点命中本层 **0**，193 点落在 SysListView32 |
| 3 | 空白桌面显示壁纸内容 | ✅ | 同上取样 |
| 4 | 普通窗口正常覆盖 | ✅ | 截图里 WorkBuddy/Chrome 正常盖住 |
| 5 | Win+D 正常显隐 | ✅ | A/B 探针本身就走 Win+D |
| 6 | Explorer 重启后重挂 | ✅ | 12:08:20 / 12:10:47 两次实测：0x052C 重建 WorkerW + 新建层，z1 正确 |
| 7 | 不破坏系统图标 | ✅ | 图标数 31 → 31，位置未变；全程未碰 DefView |
| 8 | 退出后恢复静态壁纸 | ✅ | 杀进程后 Progman 只剩 DefView + WorkerW，像素回到壁纸色 |

## 7. 遗留与提醒

- **WorkerW 不随程序退出销毁**：它是 Explorer 自己的壁纸承载层，留着是正常形态，
  删掉反而破坏系统结构。退出程序只是销毁我们那层。
- **进程被外部杀掉时，桌面不会自动恢复海景**，需要重新启动桌宠（`start.bat`）。
- 诊断阶段为了验证 0x052C 调用过一次 `SPI_SETDESKWALLPAPER` 还原壁纸。
  注册表现在是 `WallpaperStyle=10`（填充）。若原来是"跨区/Span"，需要手动改回。
- 双屏只挂主屏（0..1920），副屏保持原壁纸 —— 与既有设计一致。
