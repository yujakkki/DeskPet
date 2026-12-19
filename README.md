# DeskPet — 桌面清道夫

> 一只住在桌面角落的像素机器人：把图标按类型归位、把文件拖过去原地换格式，再给桌面铺一片跟着图标生长的像素壁纸。
## 快速开始

**普通用户**：到 [Releases](../../releases/latest) 下载 `DeskPet-1.3.0.zip`，**解压到任意目录，双击 `start.bat`**。包内自带 Python 运行时，不用装任何东西。

`Python 3.10+` · `PySide6 / Qt 6` · `Win32 API（ctypes 直调）` · `Windows 10 / 11 64 位`

**[在线演示站](https://yujakkki.github.io/DeskPet/)** · **[下载便携版](../../releases/latest)** · **[功能截图](#功能演示)**

## 功能演示

**桌面整理**

![桌面整理](promo/gifs/organize.gif)

**文件原地转换**

![文件原地转换](promo/gifs/convert.gif)

**自适应壁纸**

![自适应壁纸](promo/gifs/wallpaper.gif)

**宠物待机**（三套皮肤，右侧系列帧由 image 2.0 生成）：

| 待机动画 | 系列帧 |
| --- | --- |
| ![猫猫待机](promo/gifs/idle-cat.gif) | ![猫猫系列帧](promo/gifs/idle-cat-strip.png) |
| ![牛仔待机](promo/gifs/idle-cowboy.gif) | ![牛仔系列帧](promo/gifs/idle-cowboy-strip.png) |
| ![浮空机器人待机](promo/gifs/idle-saucer.gif) | ![浮空机器人系列帧](promo/gifs/idle-saucer-strip.png) |


**文件转换**依赖 `vendor\Filee\` 里的 `filee-cli.exe`（第三方引擎 [Filee](https://filee.sh)，体积大、授权独立，不随源码分发）：到 Filee 发布页下载便携版，解压为 `vendor\Filee\` 即可。没有它其余功能照常，仅「拖文件转格式」不可用；便携版已内置。

## 它做什么

**桌面整理**：叫它一声，它走到图标脚下，**抱起的瞬间文件真的移动、桌面图标消失**，手上随即出现这个文件的真实图标，端到屏幕中央的分类文件夹前放下。文件搬完不停，继续把剩下的快捷方式、文件夹、回收站**逐个走过去抱到边上**，排成整齐的列。**快捷方式永远不动**。

**拖文件转格式**：把文件拖到机器人身上，脚边弹出格式扇区，点一个就原地转换，失败会撞一下。

**自适应壁纸**：月球 / 海岛两套主题铺在图标底下，环形山、海岸线随图标位置生长变形；全屏看视频、玩游戏时自动暂停。

**可撤销**：撤销最近一批整理，不会留半截文件。

## 技术栈

- **语言 / 框架**：Python 3.10+，PySide6（Qt 6）负责窗口、托盘与设置界面，像素 UI 全自绘。
- **系统层**：ctypes 直调 Win32 —— 枚举 Explorer 的 `SysListView32` 读图标坐标、`LVM_SETITEMPOSITION` 落位、`WS_EX_LAYERED` + DIB 差异条带画壁纸、挂到 `WorkerW` 壁纸层、`SHQueryUserNotificationState` 判全屏。
- **图像管线**：Pillow + NumPy 逐像素生成地形、四档浅滩、岸浪与活物，确定性噪声保证重建不跳变。
- **工程化**：事务性文件移动 + 撤销、JSONL 逐步日志、GitHub Actions 自动部署演示站、`tools/make_portable.py` 内嵌 Python 打便携包。

## 使用细节

- **一次召唤做完整件事**：先搬文件（收进中央分类文件夹），再摆图标（剩下的逐个归位，从上到下填列）。
- **跨屏不搬家**：图标只在自己所在的屏幕归位，不会被拽到另一块屏。
- **桌面超过 30 个文件**：它走过来冒一句气泡提醒，但不会擅自搬，6 小时只提醒一次。
- **右键单击**弹菜单（整理 / 停止 / 撤销 / 回到默认位置 / 退出）；**右键按住拖动**可以放到任意位置，松手即记住。整理中禁止拖动，菜单照常可用。
- **第一次整理会先问你**：弹清单写明哪些文件搬到哪、重名改成什么，确认后记住规则指纹，除非改规则否则不再问。

**分类**：按类型搬进九个文件夹 —— `Word` `PDF` `PPT` `Excel` `文本` `图片` `压缩包` `安装包` `音视频`。文件夹只在第一次遇到该类型时创建。

## 转换与设置

把文件拖到机器人身上，只列出与源格式不同的目标格式；点扇区开始，脚下走进度条。PDF 额外有「PDF 工具」扇区（合并 / 拆分 / 压缩）。Esc 或点圆环中心取消，12 秒不操作自动收起。

设置窗口五页：通用（速度、体型、常驻位置）、桌面整理（提醒周期、干跑）、文件转换（输出目录、完成后动作）、宠物外形（三套皮肤）、桌面壁纸（月球 / 海岛）。

主要配置在 `config/settings.json`：`peek_period`（`off`/`daily`/`weekly`）、`bot.speed_px_per_sec`、`bot.scale`（50 / 100 / 120 / 150，100 为原尺寸）、`bot.skin`（`cat` / `cowboy` / `saucer`）、`convert.output_dir`、`rules` 分类表、`never_move` 不动清单。

## 命令行与日志

```
python cli.py plan              只读预览
python cli.py organize          执行整理（--dry-run 零改动）
python cli.py layout            只排列不搬文件
python cli.py status            批次状态
python cli.py undo --last       撤销
```

`logs/moves-YYYYMMDD.jsonl` 记每一步，`state/undo/<批次>.json` 存撤销数据。验证脚本见 [tools/README.md](tools/README.md)，常用：

```
tools/probe_icons.py        打印桌面图标坐标（只读）
tools/test_fsops.py         临时目录验证移动 / 日志 / 撤销
tools/test_choreography.py  临时目录验证完整演出链路
```

## 反馈与更新

**反馈**：右键机器人 →「反馈 bug」，写一句「发生了什么 / 怎么复现」，会自动附上脱敏环境信息（版本、系统、屏幕、体型、日志尾巴，**不含文件名**），直接发到 `feedback.email` 对应的邮箱。发信凭据走项目根 `.env`（已 gitignore）。

**更新**：启动 15 秒后查一次 GitHub Releases 最新 tag，之后每 24 小时一次；有新版本冒气泡提示。只发 `GET /releases/latest`，UA 里只有版本号；`update.repo` 与 `feedback.repo` 都为空时**完全不联网**。

## 项目结构

```
DeskPet\
├─ start.bat / start-debug.bat / setup.bat   入口
├─ run.py / cli.py                           启动与命令行
├─ petbot\
│  ├─ desktop\    读图标坐标、分类规则、排列
│  ├─ fsops\      移动 / 日志 / 撤销（事务性）
│  ├─ convert\    拖文件转格式、filee-cli 桥、圆环窗口
│  ├─ ui\         机器人窗口、精灵、演出编排、托盘、设置窗口
│  ├─ scene\      壁纸层：月球 / 海岛（地形、浪、活物）
│  ├─ overlay\    场的唯一定义：图标 → 离岸距离码值
│  └─ core\       编排器与数据模型
├─ assets\        美术资产（保留所有权利，见 LICENSE）
├─ config\        脱敏默认配置
├─ docs\          设计文档与阶段结论
└─ tools\         探测 / 自测 / 预览脚本
```

## 壁纸层挂不上怎么办

自适应壁纸要挂进 Explorer 的桌面窗口树，不同机器差别很大：顶层有几个 `WorkerW`、
壁纸层归谁、图标层是不是不透明，都不一样。所以现在的流程是**先探测、再选路、失败自动降级**：

1. 启动时先**改造并看清桌面**：Classic 桌面若还停在「图标层直挂 Progman」的老结构，
   会给 Progman 发 `0x052C`（动态壁纸工具的标准做法）让 Explorer 把图标和壁纸分成
   两棵子树；然后枚举 Progman / DefView / 所有 WorkerW 及其归属进程；
2. 按「最稳 → 最保底」排一张方案表，逐条尝试，每条都用**屏幕像素**验证真的上屏了；
3. 挂上之后由看门狗守着：父窗口被销毁、易主、层级漂了，都会**销毁重建并重新选路**，
   而不是对着一个僵尸句柄空转；
4. 成功的方案记在 `state/host_strategy.json`，下次启动直接走它。

排查：

```powershell
python tools/probe_desktop.py     # 看结构、选路、上次成功的方案
```

`logs/desktop-YYYYMMDD.jsonl` 记录了每次探测的结构和每条方案的成败；
`logs/scene-*.log` 里 `create hwnd=... kind=...` 那一行说明实际用了哪条路。
`kind=toplevel` 表示这台机器的桌面树不可用，走了「顶层窗口 + 图标挖洞」的兜底，
介意观感可以在 `config/settings.json` 的 `scene.host_fallback` 里关掉。
机制细节见 [docs/desktop-host.md](docs/desktop-host.md)。

## 已知限制

- 壁纸开着可能会导致打lol掉帧，建议游戏前关闭。
- `LVM_SETITEMPOSITION` 落到已被占用的格子会让 Explorer 对调图标，所以先把图标挪进空白暂存格，目标格腾空后再落位。
- 每写一次位置 Explorer 会重绘整片图标区，整批写入包在 `WM_SETREDRAW(0/1)` 里，最后只重绘一次。
- 混合刷新率双屏下动画用固定 16ms tick，不受刷新率影响。
- 机器人窗口不抢焦点，但为了右键菜单和拖动，那块约 64×140 像素会吃掉鼠标事件。
- 便携版不打包 exe，杀软若提示：本项目只做 `MoveFile` 和读取图标坐标，联网仅用于反馈与更新（都可关）。

## 致谢

- [Filee](https://github.com/KnifeLemon/Filee)（[filee.sh](https://filee.sh)，MIT）：转换引擎与 260+ 格式支持全部来自 Filee。
- [Deskland](https://deskland.app)：自适应壁纸的玩法参考，两套主题是照这个思路自己实现的。
- [缝合像素字体 Fusion Pixel](https://github.com/TakWolf/fusion-pixel-font)（OFL）：设置窗口与气泡的中文像素字。

## 授权

本仓库**代码**以 [MIT](LICENSE) 许可开源；`assets/` 下的**美术资产**（像素角色、皮肤、场景素材）**保留所有权利**，禁止复制、再分发、二次创作与商用。字体遵循其自带 OFL 许可。详见 [LICENSE](LICENSE)。
