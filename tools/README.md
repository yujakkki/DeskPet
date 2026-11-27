# tools/ 索引

42 个脚本按用途分组。**路径不要改**：`docs/阶段A–D` 和 `.workbuddy/` 里有 20+ 处写死了
`tools/xxx.py`，挪动会打断历史记录里的命令。

## 日常入口

| 脚本 | 作用 |
|---|---|
| `run_scene.py` | 海景**常驻**挂到桌面上跑（不是跑几秒就撤的验证脚本） |

## 预览出图（离线看效果，不碰真实桌面）

| 脚本 | 作用 |
|---|---|
| `preview_terrain.py` | 拿真实图标位置离线合成一张「海 + 岛屿」整屏图 |
| `preview_waves.py` | 地形 + 8 帧浪循环铺到桌面跑一段，实机验证沿岸浪 |
| `preview_creatures.py` | 滩岛 + 沿岸浪 + 海鸥 + 帆船一起铺上桌面 |
| `preview_sea.py` | 一张真实图片铺到壁纸层，看「图标踩在画面上」对不对味 |
| `preview_gif.py` | 把真实搬运演出渲染成 GIF 供肉眼 review |
| `render_ring_preview.py` | 只画格式圆环到 PNG，不用启动桌宠 |
| `render_candidates.py` | 输出 32×32 像素机器人候选图 |
| `ai_preview.py` | 按真实屏幕尺寸预览 AI 生成的机器人概念图 |
| `make_theme.py` | 按已认可的参考图程序化生成主题素材（海面基底 + 沙纹理） |
| `try_ocean.py` | 海面基底候选，只出图不改管线 |

## 精灵与素材生成

| 脚本 | 作用 |
|---|---|
| `build_cream_sprites.py` | 从 cream Game Boy 机器人切出整套动画帧 |
| `recolor_cream.py` | 把 Game Boy 四级灰度重映射成 vanilla-cream 色阶 |

## 自测（headless，全用临时目录，不碰真实桌面）

| 脚本 | 作用 |
|---|---|
| `test_tidy_flow.py` | 整理阶段：假机器人 + 真图标坐标跑完整链路 |
| `test_fsops.py` | 移动 / 日志 / 撤销的事务性 |
| `test_choreography.py` | 用临时目录样本跑完整演出链路 |
| `test_convert_ring.py` | 格式圆环的无头检查 |
| `test_idle_drag.py` | 待机帧、相位回绕、右键拖动的回归 |

## 截图与实机取证

| 脚本 | 作用 |
|---|---|
| `desktop_shot.py` | 抓到壁纸层（别的窗口盖着也能抓） |
| `shot_desktop.py` | 抓桌面：先临时最小化挡屏大窗口，抓完放回 |
| `watch_desktop.py` | 盯桌面窗口树变化，新窗口连同样式记进日志 |
| `stability_layer.py` | 壁纸层长稳测试，盯 30 分钟 |
| `check_clickthrough.py` | 点击穿透验证：桌面上任何一点最顶层都不该是我们 |

## 一次性探针（阶段 A，**已有结论，别再改**）

18 个 `probe_*.py` 记录的是「哪条 Win32 路走得通」的判定过程。它们是**决策证据**，
不是可复用工具。想推翻阶段 A 的结论，再去读它们，别删。

`probe_carrier` / `probe_defview_below` / `probe_desktop_host` / `probe_layered_child` /
`probe_matrix` / `probe_paint_modes` / `probe_pw_layer` / `probe_raw_child` /
`probe_scene_layer` / `probe_wallpaper` / `probe_wallpaper_app` / `probe_wallpaper_layer` /
`probe_workerw` / `probe_icons` / `probe_field` / `probe_overlay` / `probe_sandpad` /
`probe_filee`

## 一次性迁移

| 脚本 | 作用 |
|---|---|
| `migrate_legacy.py` | 把旧目录布局里的文件重新归档，只在搬家时用一次 |
