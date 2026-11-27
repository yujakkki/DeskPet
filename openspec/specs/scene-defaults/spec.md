# scene-defaults Specification

## Purpose

约束海景场景里「默认关闭、必须经用户批准才能开启」的可调参数。这类参数是用户明确否决过的默认值，代码保留但默认值不许动，防止 AI 或后续开发把它当成未完成的开关直接打开。

## Requirements

### Requirement: 默认关闭参数清单
系统 SHALL 保持以下场景参数默认为关闭或零值：`open_waves=0`、`decor_count=0`、`dome_shade=1.0`。对应实现 MUST 保留在代码中，不得删除。

#### Scenario: 用户未明确要求开启
- **WHEN** 用户没有明确要求打开某个默认关闭参数
- **THEN** 系统 SHALL 按默认值运行，且开发者 MUST NOT 修改该默认值

#### Scenario: 用户要求开启
- **WHEN** 用户明确要求开启某个默认关闭参数
- **THEN** 开发者 SHALL 先通过点选弹窗确认，再修改默认值或经配置临时开启

### Requirement: 否决原因可追溯
系统 SHALL 保留每个默认关闭参数被否决的原因，记录在 `AGENTS.md` 或对应模块注释中。

#### Scenario: 新会话接手
- **WHEN** 新的 AI 会话准备修改场景参数默认值
- **THEN** 它 MUST 能在 `AGENTS.md` 或模块注释中找到该参数的否决原因
