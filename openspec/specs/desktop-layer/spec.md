# desktop-layer Specification

## Purpose

约束把 Qt 画面挂到桌面图标下方的实现方式与绘制规则。这些规则来自阶段 A–D 的实测结论，违反会导致主线程死锁、渐变硬折痕或拖动残影。

## Requirements

### Requirement: 主线程不直接调用壁纸层
Qt 主线程 MUST NOT 直接调用 `WallpaperLayer.*`；上屏 MUST 由后台线程执行。

#### Scenario: 主线程需要更新画面
- **WHEN** Qt 主线程产生新的一帧
- **THEN** 它 SHALL 把帧投递给后台线程，由后台线程执行 `InvalidateRect` 与 `UpdateWindow`

### Requirement: 移动元素的脏区
系统 SHALL 让移动元素的脏区同时覆盖旧位置与新位置。

#### Scenario: 元素移动一帧
- **WHEN** 机器人或活物从旧位置移到新位置
- **THEN** 重绘区域 MUST 是旧框与新框的并集

### Requirement: 帧率一致
系统 SHALL 保证浪的生成帧率与播放帧率相等。

#### Scenario: 播放浪循环
- **WHEN** 播放 40 帧浪循环
- **THEN** `wave_fps` MUST 等于 `fps`（当前均为 16）

### Requirement: 禁用两类绘图手法
系统 MUST NOT 用 `rotate()` 制作渐变，也 MUST NOT 用 Bayer 抖动制作泡沫或浪尾。

#### Scenario: 绘制渐变或泡沫
- **WHEN** 需要渐变或泡沫纹理
- **THEN** 渐变 MUST 逐行或逐像素直接生成，噪声 MUST 使用 `Image.effect_noise`
