# DeskPet — 桌面清道夫

> 一只住在桌面角落的像素机器人：帮你把图标按类型归位、把文件拖过去原地换格式，再给桌面铺一片跟着图标生长的像素壁纸。

`Python 3.10+` · `PySide6 / Qt 6` · `Win32 API（ctypes 直调）` · `Pillow / NumPy` · `Windows 10 / 11`

![桌面整理演示](promo/organize-poster.png)

**在线演示站**：[yujakkki.github.io/DeskPet](https://yujakkki.github.io/DeskPet/) —— 三个功能的逐帧动图都在里面，可直接嵌作品集。

一个像素风小机器人住在桌面上。你叫它一声，它走到图标脚下、**抱起的瞬间文件就真的搬进文件夹、桌面图标消失**，机器人手上随即出现这个文件的真实图标、把它端到屏幕中央的分类文件夹前放下。**快捷方式不动**。文件搬完之后它不停，继续把桌面上剩下的快捷方式、文件夹、回收站**一个个抱到边上排成整齐的列**——不是刷新一下就挪过去，是逐个走过去搬的。

## 功能演示

| 桌面整理 | 文件原地转换 | 自适应壁纸 |
| --- | --- | --- |
| ![桌面整理](promo/organize-poster.png) | ![文件转换](promo/convert-poster.png) | ![自适应壁纸](promo/wallpaper-poster.png) |
| [看动图](https://yujakkki.github.io/DeskPet/assets/demo/organize.html) | [看动图](https://yujakkki.github.io/DeskPet/assets/demo/convert.html) | [看动图](https://yujakkki.github.io/DeskPet/assets/demo/wallpaper.html) |

搬运细节 GIF：![机器人抱起图标的瞬间](promo/carry-fx.gif)

## 技术栈

- **语言 / 框架**：Python 3.10+，PySide6（Qt 6）做窗口、托盘与设置界面；像素 UI 全自绘，不走 QSS。
- **系统层**：ctypes 直调 Win32 —— 枚举 Explorer 的 `SysListView32` 读图标坐标、`LVM_SETITEMPOSITION` 落位、`WS_EX_LAYERED` + DIB 差异条带画壁纸、挂到 `WorkerW` 壁纸层、`SHQueryUserNotificationState` 判全屏。
- **图像管线**：Pillow + NumPy 逐像素生成地形、四档浅滩、岸浪与活物，确定性噪声保证重建不跳变。
- **工程化**：事务性文件移动 + 可撤销、JSONL 逐步日志、GitHub Actions 自动部署演示站、`tools/make_portable.py` 内嵌 Python 打便携包。

> **授权**：本仓库**代码**以 [MIT](LICENSE) 许可开源；**美术资产**（`assets/` 下的像素角色、皮肤、场景素材）**保留所有权利**，禁止复制、再分发、二次创作与商用。字体文件遵循其自带的 OFL 许可。详见 [LICENSE](LICENSE)。

## 下载与启动

**普通用户**：到 [Releases](../../releases) 下载 `DeskPet-x.y.z-portable.zip`，**解压到任意目录，双击 `start.bat` 直接运行**——包里自带 Python 运行时，不用装任何东西。想让它开机自启，把 `start.bat` 的快捷方式放进 `shell:startup` 即可。

**开发者**：

```
git clone <本仓库>
cd DeskPet
setup.bat      装 Python 3.10+ 并勾选 Add to PATH，此脚本建 .venv 装依赖
start.bat      启动
```

托盘出现一个小机器人图标，机器人自己也**直接站在桌面上**（默认主屏右下角），没事会自己眨眼、微微活动。调试用 `start-debug.bat`（有控制台，会显示错误）。

## 目录

```
DeskPet\
├─ start.bat / start-debug.bat / setup.bat   入口
├─ run.py            启动托盘 + 机器人
├─ cli.py            命令行：plan / organize / layout / undo / status
├─ petbot\           源码
│  ├─ desktop\       读桌面图标坐标、分类规则、排列、建文件夹
│  ├─ fsops\         移动/日志/撤销（事务性）
│  ├─ convert\       拖文件转格式：扇区表、filee-cli 桥、圆环窗口
│  ├─ ui\            机器人窗口、像素精灵、演出编排、托盘、设置窗口
│  ├─ scene\         桌面壁纸层：月球 / 海岛场景（地形、浪、活物）
│  ├─ overlay\       场的唯一定义：图标 → 离岸距离码值
│  └─ core\          编排器与数据模型
├─ config\settings.default.json   脱敏默认配置（首次启动复制为 settings.json）
├─ assets\           美术资产（保留所有权利，见 LICENSE）
├─ tools\            探测/自测/预览/截图/迁移脚本（分组见 tools\README.md）
├─ docs\             设计文档与阶段结论
├─ logs\  state\     运行日志与撤销记录（不进仓库）
└─ vendor\           第三方（转换引擎 filee-cli，需自行放置，不进仓库）
```

**文件转换**依赖 `vendor\Filee\` 里的 `filee-cli.exe`（第三方转换引擎，体积大、授权独立，不随仓库分发）：到 Filee 的发布页下载便携版，解压为 `vendor\Filee\` 即可。没有它，其余功能全部照常，仅「拖文件转格式」不可用。

## 怎么使唤它

托盘菜单「整理桌面…」或右键机器人菜单开整。机器人一次处理一件：**走到图标旁 → 抱起（这一刻文件真移动、桌面图标消失，手上出现该文件真实图标）→ 端到屏幕中央的文件夹前 → 放下**。文件夹不是预先建好的——某类文件的第一件被搬时，机器人才走到中央当场创建它。机器人和手上图标都在独立图层，斜线走也不会吸附桌面网格，节奏偏快，速度可在配置里调。

整理随时可停（托盘或右键菜单「停止整理」，停在安全点，不会有半截文件）、可撤销最近一批（「撤销上一批」）。

**一次召唤做完整件事**，不需要另外点「对齐」，分两个阶段不间断：

先是**搬文件**——分类文件夹收进屏幕中央的紧凑方块（按实际存在的类别排，不留空洞）。

然后是**摆图标**——桌面上剩下的东西（快捷方式、你自己建的文件夹、回收站）由机器人**逐个走过去、抱起来、放到边上**，压成整齐的列，填格从左上角开始、每列到底再换下一列。这一步是看得见的动作，不是后台刷新。**跨屏不搬家**：图标只在自己所在的那块屏幕上归位，不会被拽到另一块屏。

整个搬动过程 Explorer 的绘制是冻结的，只在最后刷一帧——所以不会出现「图标不停闪烁、自己重新排序」的画面。

桌面文件超过 30 个时，它会自己走过来看一眼、冒一句气泡，**但不会擅自搬**。6 小时只提醒一次。

**右键单击机器人**弹出功能菜单：整理桌面 / 停止整理 / 撤销上一批 / 回到默认位置 / 退出（和托盘菜单一致，会按当前状态禁用不可用的项）。**右键按住拖动**则把它放到任何位置（包括另一块屏），松手即记住，重启后还在那儿；手抖几像素仍算单击，不会误拖。待机时循环三帧：睁眼 → 眨眼 → 履带轻动。整理过程中**禁止拖动但菜单照常可用**——拖动会丢掉编排器的回调，把抱文件的动作卡在半路。

## 拖个文件来转格式

把文件**拖到机器人身上**，它脚边弹出一圈格式扇区：拖进去的是图片就只给 JPG / PNG / WEBP / GIF / ICO / PDF，源格式本身不会出现（拖 `.jpg` 就没有 JPG）。点一个扇区，机器人抱起文件、脚下走进度条，转完放下并冒气泡；失败就撞一下（`bump` 帧）。PDF 多一个「PDF 工具」扇区，点开是合并 / 拆分 / 压缩。Esc 或点圆环中心取消，12 秒不操作自动收起。

扇区表在 `config/settings.json` 的 `convert.ring`（留空用内置表），转换引擎是 `vendor\Filee\` 目录里的 `filee-cli.exe`，不自己实现转换。图片 / PDF / 3D / 压缩包开箱可用；音视频要 FFmpeg、文档互转要 Pandoc + LibreOffice，在 Filee 设置里装一次即可（`vendor\Filee\filee-cli.exe engines install ffmpeg`）。

## 第一次会先问你

首次整理弹一个清单，写明哪些文件搬到哪个文件夹、重名的会改成什么名字。确认后记住规则指纹；只要不改 `config/settings.json` 里的分类规则，之后不再问。改了规则会重新回到预览态。

## 分类与不动清单

按类型搬到桌面平铺的九个文件夹：`Word` `PDF` `PPT` `Excel` `文本` `图片` `压缩包` `安装包` `音视频`。文件夹只在第一次遇到该类型时才创建，位置固定为屏幕中央的 3 列网格，按实际存在的类别紧凑排列。

**永远不动**：`.lnk` 快捷方式、`.js` `.ini` `.tmp` 等未知或临时类型、所有文件夹、隐藏/系统文件、Word 锁文件（`~$` `~WRL` 开头）、`desktop.ini`。目标文件夹已存在就直接合并进去，不新建 `(1)` 文件夹；同名文件改成 `文件名 (1).docx`，绝不覆盖。

## 配置

全部在 `config/settings.json`，改完重启生效（设置窗口里的改动即时生效）：`peek_period` 整理提醒周期（`off`/`daily`/`weekly`）、`dry_run` 干跑、`bot.speed_px_per_sec` 走路速度（默认 900，调小更慢）、`bot.frame_ms` 走路帧时长、`bot.idle_frame_ms` 待机帧时长（默认 260，调大更慢）、`bot.scale` 机器人体型百分比（**100 = 原尺寸**，可选 50 / 100 / 120 / 150）、`bot.skin` 宠物外形（`assets/skins/` 下的目录名：`cat` / `cowboy` / `saucer`）、`bot.home` 常驻位置（程序自动写，设置窗口也能一键取当前落脚点）、`convert.output_dir` 转换结果保存目录（空 = 与源文件同目录）、`convert.after_finish` 转换完成后动作（`open` 打开输出目录 / `none`）、`rules` 扩展名分类表、`never_move` 不动清单。全局热键已移除，`ctrl+alt+d` 等不再生效。

机器人美术放在 `assets/sprites/`，11 张 64×112 透明 PNG（本体 64×88、脚线第 88 行）+ 托盘图标 `tray.png`。奶油四色像素造型，改图用 `tools/build_cream_sprites.py` 从 `assets/sprite_src/gameboy_cream_1024.png` 重新生成全部帧。

## 日志与撤销

`logs/moves-YYYYMMDD.jsonl` 记每一步（先 `planned` 再 `done`），`state/undo/<批次>.json` 存批次头。命令行：

```
.venv\Scripts\python.exe cli.py plan             只读预览
.venv\Scripts\python.exe cli.py organize --dry-run --yes   干跑，零改动
.venv\Scripts\python.exe cli.py layout           只排列不搬文件
.venv\Scripts\python.exe cli.py status           看批次状态（含中断检测）
.venv\Scripts\python.exe cli.py undo --last      撤销
```

## 验证脚本

```
tools/probe_icons.py        打印桌面图标真实坐标（不改动）
tools/desktop_shot.py       离屏截取桌面图层，窗口遮挡也能截（不改动）
tools/preview_gif.py        按真实计划渲染搬运预览（preview/index.html）
tools/test_fsops.py         临时目录验证移动/日志/撤销
tools/test_choreography.py  临时目录验证完整演出链路
tools/test_tidy_flow.py     打乱几个真实图标，用假机械人跑完「摆图标」阶段并校验归位（会短暂移动真实图标，跑完自动复原）
tools/test_idle_drag.py     无头验证待机帧循环、右键菜单 / 拖动判定（不碰桌面）
tools/migrate_legacy.py     把旧分类文件夹的内容按新规则重新归类（默认只打印计划）
run.py --walk-demo          只走路表演，不移动文件
run.py --smoke              托盘启动 2.5 秒后退出
```

## 桌面壁纸场景

设置窗口 →「桌面壁纸」可切换**月球**与**海岛**两套主题，作为活的桌面壁纸铺在图标底下（不抢图标、不抢鼠标）。月球上有宇航员漫步、环形山会随桌面图标的位置生成与变形、散落石头和基地舱被新坑埋掉时会粒子化搬家；海岛有岸浪、海鸥和小艇，图标离岸越远海越深。全屏看视频 / 玩游戏时场景自动暂停，退出自动恢复。

## 反馈 bug

**右键机器人 →「反馈 bug」**，弹出一个像素风对话框：写一句「发生了什么 / 怎么复现」，点「发送到邮箱」。正文会自动带上环境信息（版本、系统、屏幕、体型、海景日志尾巴，**不含文件名**），直接发到 `config/settings.json` 的 `feedback.email`。

- 「复制信息」把描述 + 环境信息整段放进剪贴板，「去 GitHub」打开 issue 页（`feedback.repo` 填了 `用户名/仓库名` 才出现）。
- 发信凭据在项目根 `.env`（已 gitignore）：`FEEDBACK_IMAP_USER` / `FEEDBACK_IMAP_PASS` 复用，走 `smtp.qq.com:465`。分发出去的版本没有 `.env`，点发送会退回复制 + 打开邮件客户端。
- GitHub 侧 `.github/ISSUE_TEMPLATE/bug.yml` 强制填「发生了什么 / 怎么复现 / 环境信息」三栏，闪烁、裂缝这类问题还会要求截图。

维护者收信：项目根建 `.env`（已 gitignore）写 `FEEDBACK_IMAP_USER` / `FEEDBACK_IMAP_PASS`（QQ 邮箱设置里开 IMAP 拿的授权码，不是登录密码），然后

```
.venv\Scripts\python.exe tools\fetch_feedback.py          # 只抓新的
.venv\Scripts\python.exe tools\fetch_feedback.py --days 30   # 补抓最近 30 天
.venv\Scripts\python.exe tools\fetch_feedback.py --list      # 只列邮件
```

新邮件落成 `feedback/inbox/*.md`（附件在 `files/`），直接交给 agent 分析；已读位置记在 `feedback/.state.json`，重复跑不会重复落盘。

## 更新推送

启动 15 秒后查一次 GitHub Releases 的最新 tag，之后每 `update.check_hours`（默认 24）小时一次；发现比当前版本新，机器人冒一句「有新版本 vX.Y.Z」，托盘和右键菜单里出现「下载新版本 …」，点开浏览器到发布页。

只发一个 `GET /releases/latest`，UA 里只有版本号，不带机器或用户标识；仓库没配（`update.repo` 与 `feedback.repo` 都空）时**完全不联网**。不想联网就在 `config/settings.json` 里设 `"update": {"enabled": false}`，菜单留着「检查更新」手动点。

## 已知限制

- 图标坐标靠读 Explorer 的 `SysListView32`。壁纸软件把桌面视图挪到 `WorkerW` 下有兜底枚举；真读不到时降级成剧场模式（照常搬文件，机器人走固定点）。
- `LVM_SETITEMPOSITION` 落到**已被别的图标占用**的格子时，Explorer 会把两个图标对调，所以「挨个搬到位」永远收敛不了。做法是先把要动的图标挪进**空白暂存格**，等所有目标格都腾空了再落位。暂存期间绘制是冻结的，用户看不到中转过程。
- 每写一次位置 Explorer 就重绘整片图标区，几十个连在一起就是「图标不停闪烁、自己重新排序」。整批写入包在 `WM_SETREDRAW(0/1)` 里，只在最后 `RedrawWindow` 一次。
- 图标框（图案+文字）几乎和格子一样高。最底下一行的格子如果贴着工作区下沿，Explorer 会把图标往上挤一格，正好撞上邻居。所以行网格只保留「能完整放下一个图标框」的行。
- 网格相位从现存图标里**出现次数最多的余数**反推，不用客户端原点推——双屏下客户端原点是 −1920，直接推会整体偏半格。一个随手拖歪的图标也不会把整张网格带偏。
- 机器人窗口不抢焦点（显式 `WS_EX_NOACTIVATE`），但为了能右键单击出菜单、右键拖动换位，**不再鼠标穿透**：机器人那块约 64×140 像素的矩形会吃掉鼠标事件；整理进行中只禁拖动、不禁菜单。
- 混合刷新率双屏下动画用固定 16ms tick，不受显示器刷新率影响。
- 便携版内嵌官方 Python 运行时 + 依赖，源码直跑、不打包 exe；杀软若提示，本项目只做 `MoveFile`、读取桌面图标坐标，联网仅用于「反馈邮件」和「检查更新」（都可关）。

## 致谢

- [Filee](https://github.com/KnifeLemon/Filee)（[filee.sh](https://filee.sh)，MIT）：本项目「拖文件转格式」直接调用它的 `filee-cli.exe`，转换引擎和 260+ 格式支持全部来自 Filee，不重复造轮子。
- [Deskland](https://deskland.app)：自适应壁纸的玩法参考——它先证明「壁纸绕着图标长」成立，海岛 / 月球两套主题是我按这个思路用自己的地形管线实现的。
- [缝合像素字体 Fusion Pixel](https://github.com/TakWolf/fusion-pixel-font)（OFL）：设置窗口、气泡里的中文像素字。

## 联系

问题 / 建议走 [Issues](../../issues)；想直接发邮件用软件内「反馈 bug」，正文会自动附带脱敏的环境信息。
