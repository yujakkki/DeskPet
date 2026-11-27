# 桌宠 / DeskPet — 项目长期记忆

**路径**：`E:\Postgraduate stage\日常\桌宠`（2026-11-25 从 `gihub好用项目\deskpet` 整体搬来，原目录已删）
**同目录的 `Filee-source\` 是另一个 .NET 项目源码，与本应用无关，别混改。**

## 是什么
像素风机器人桌宠。**启动即常驻桌面**（默认主屏右下），待机循环眨眼 + 履带微动；**右键单击弹功能菜单**（整理/停止/撤销/回默认位置/退出），**右键按住拖动**换位，松手存 `bot.home`，重启恢复。召唤后一件件走到图标脚下，**抱起瞬间真 MoveFile、桌面图标消失**，手上出现该文件真实系统图标，端到屏幕中央分类文件夹放下。快捷方式/未知类型/隐藏文件不动。

**拖文件到机器人身上可转格式**（2026-11-26 加）：识别扩展名 → 弹一圈格式扇区（排除源格式本身）→ 点扇区 → 抱起 + 脚下进度条 → 转换完放下冒气泡、失败撞一下。引擎复用隔壁 `Filee\filee-cli.exe`，不自己写转换。代码在 `petbot/convert/`（categories 扇区表 / bridge 桥 / ring 圆环窗）。

## 技术栈
系统 Python 3.13 + 项目内 `.venv`（PySide6-Essentials 6.12 + pillow），ctypes 直调 Win32，无 pywin32，不打包 exe。入口 `start.bat`（纯 ASCII + CRLF），热键 Ctrl+Alt+D/S/Z。

`RobotWindow` 为收右键交互**去掉了 `Qt.WindowTransparentForInput`**，改靠显式 `WS_EX_NOACTIVATE`（`SetWindowLongPtrW` 加 `win32defs.py` 声明）保证不抢焦点。**同一个右键两种手势**：按下记录 `_press_global`，位移超过 `QApplication.startDragDistance()`（10px）才算拖动，否则 release 时回调 `_on_context_menu(x, y)` 弹菜单。整理中只把 `_drag_allowed` 置 False（菜单仍可用），否则会丢弃 `_on_arrive` 把编排器卡死。菜单用 `QTimer.singleShot(0, menu.exec)` 延迟弹出，避免在鼠标事件里嵌套模态循环。默认落点用 `primaryScreen().availableGeometry()`，重启时用 `_on_screen()` 校验旧位置（换屏/拔屏兜底）。`setMask()` 只留脚线以上的可点击区域，脚下透明带不吃桌面右键。

## Win32 硬实测（重踩过，别想当然）
- 桌面图标在 `Progman → SHELLDLL_DefView → SysListView32`，WorkerW 兜底。
- `SendMessageTimeoutW` 返回值只是成功标志，**真值在输出参数**（LVM_GETITEMCOUNT 曾只读到 1）。
- `LVITEMW` x64 = 88 字节，`iGroup` 必须写全否则远程内存错位。
- `LVM_SETITEMRECT` 的 `left` 是入参也是出参（LVIR_BOUNDS=0 / LVIR_ICON=1）。
- 图标跨双屏，坐标必须 `ClientToScreen`（左屏是负坐标）。
- **`LVM_SETITEMPOSITION` 落到已占用格子时 Explorer 会把两个图标对调** → 排列必须多轮收敛。
- 网格相位要用**出现次数最多的余数**（`left % pitch`）标定，不能用 `ClientToScreen(0,0)` 推（双屏下是 −1920，会整体偏半格），也不能用 min（一个歪图标就带偏）。
- 实测 pitch = (76, 100)，origin = (0, 5)。
- 删除/新建文件后要用 `SHCNE_DELETE` / `SHCNE_CREATE` + **精确路径**通知，`SHCNE_UPDATEDIR` 太笼统会延迟好几秒。
- 离屏截桌面：对 Progman 用 `PrintWindow(PW_RENDERFULLCONTENT=2)` + `GetDIBits`，窗口遮挡也能截。

## 布局规则
- 9 类：Word / PDF / PPT / Excel / 文本 / 图片 / 压缩包 / 安装包 / 音视频。
- 分类文件夹 → 屏幕中央 3×3 紧凑块（只排实际存在的类别，不留空洞）。
- 其余可见桌面项 → 按显示器各自压成整齐的列（列优先、从该屏左上角起、每列到底换列），**跨屏不搬家**。公共桌面（`C:\Users\Public\Desktop`）和命名空间项（回收站）也要算进去。
- **排列是「整理桌面」的一部分**，不做单独按钮。**且必须由小金人逐个走过去搬**（2026-11-26 用户明确要求），不能静默刷新到位。
- 流程两段：**搬文件**（分类文件夹落中心 3×3）→ **摆图标**（剩下的快捷方式/文件夹/回收站逐个抱到边上成列）。

## 桌面图标坐标硬坑（2026-11-26 全踩过）
- `LVM_SETITEMPOSITION` 落到**已占用格子**会交换两个图标 → 挨个搬永远收敛不了。正解：先挪进**空白暂存格**，目标格全空后再落位。
- 每写一次位置 Explorer 重绘整片图标区 → 几十个连起来就是「闪烁重排」。正解：整批 `WM_SETREDRAW(0/1)` + 最后 `RedrawWindow` 一次。
- **规划的目标不能依赖当前坐标排序**（搬完顺序变了 → 目标变 → 震荡）。用 `it.index` 这种稳定键。
- **行网格必须预留图标框高度**：`y + pitch <= work_area_bottom`。图标框高 89 / pitch 100，最后一格贴底会被 Explorer 往上挤一格，正好撞邻居。
- 拿不到文件路径的图标（回收站、UWP 磁贴）不能移动，但仍要**占住自己的格**（`pinned`），否则会留洞或被覆盖。
- `QFileIconProvider` 对 `.lnk` 只返回 **32×32** → 必须 `symLinkTarget()` 取目标文件再要图标（256px）。
- **`QDropEvent` 没有 `globalPosition()`**，Qt6 只有 `position()` 局部坐标 → `mapToGlobal(event.position().toPoint())`。写错就是拖放静默失效。
- **桌宠跑在 pythonw.exe 下**（无控制台）→ 调 console 子进程必须 `subprocess.Popen(creationflags=CREATE_NO_WINDOW)`；PySide6 也没有 `QProcess.setCreateProcessArgumentsModifier`，用 QProcess 会每个转换弹一次黑框。
- **`QPainterPath.arcTo()` 的 sweep 方向与屏幕坐标相反**（y 向下时角度增加是顺时针，但 arcTo 正角度画逆时针）→ 环形扇区一律用**采样点多边形**画，不要用 arcTo。用错会画成互相覆盖的大块、并盖掉先画的文字。
- 无头测拖放：先发 `QDragEnterEvent`（accept）再**直接调** `bot.dropEvent(ev)`；光 `sendEvent(drop)` 不会触发。
- 离屏渲染中文全变豆腐块（offscreen 平台不加载 CJK 字体）→ 出效果图要用真实 windows 平台 + `WA_DontShowOnScreen` 抓图。

## 陷阱清单
- bat 必须纯 ASCII + CRLF，Write 工具默认 UTF-8+LF 会让 cmd(GBK) 拆坏 `if not exist` 块。
- `QFileIconProvider.pixmap(w,h)` 忽略尺寸返回 256px，且四周有大量透明边距 → 必须裁边距再 `scaled()`；真实桌面图标 76×52。
- PySide6 装包会被 WorkBuddy 批量删除保护拦（exit 2），分批装或只装需要的。
- 移动过的 `.venv`：`pyvenv.cfg`/`activate*` 里的旧路径可用 sed 修，但 `pip.exe` 等 exe 启动器内部路径烤死 → 一律用 `python -m pip`。
- 测试/干跑用临时目录时，`arrange` 和 `stage` 必须靠 `is_real_desktop()` 护栏拦住，否则会去动真实桌面图标。
- `frame_pixmap(state, phase, ...)` **不按状态帧数取模**时，phase≥2 会静默回退到帧 0 → walk/carry 动画 180ms 后冻住。`Animator.set_state()` 必须重置 `_elapsed`，否则切状态从任意帧开始。idle 帧速单独设（`idle_frame_ms=260`），90ms 的眨眼会像故障。

## 常用命令
```
.venv\Scripts\python.exe cli.py plan | organize --dry-run --yes | layout | status | undo --last
.venv\Scripts\python.exe tools\preview_gif.py      # 生成 preview/index.html
.venv\Scripts\python.exe tools\desktop_shot.py     # 离屏截桌面
.venv\Scripts\python.exe tools\test_tidy_flow.py   # 打乱真实图标跑完整「摆图标」阶段并校验归位
.venv\Scripts\python.exe tools\test_idle_drag.py   # 无头验证待机帧循环 + 右键拖动
.venv\Scripts\python.exe run.py --smoke            # 启动冒烟
```
