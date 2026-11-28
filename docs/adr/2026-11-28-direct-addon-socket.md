# ADR 2026-11-28：直连官方 add-on 的 socket，不经过 MCP，不做宿主插件

状态：已接受。

## 背景

agent 需要操作正在运行的 Blender：执行 Python、截图、渲染。Blender 官方的 Blender Lab MCP add-on（`lab_blender_org/mcp`，要求 Blender ≥ 5.1）在 Blender 内开一个 TCP 端口，接收一段 Python 代码并在 Blender 里执行，返回 JSON。add-on 自带的 MCP 服务端只是把 MCP 工具调用转成这个 socket 请求。

已有的接入方式：

1. **dsh-blender-plugin**：DSH 插件，十几个模型工具加作业层、事务回滚、配方库，还有隐藏桌面 GUI 的 Win32 辅助程序。功能多，但只服务 DSH，自带一个 Blender 端 add-on，跟官方 add-on 并行维护。
2. **经 MCP 的命令行包装**：在官方 MCP 服务端前面再套一层 MCP 客户端转命令行。多一个进程和一层协议，收益只是工具描述。
3. **blender-agent-sdk**：不经 MCP 的 Python SDK，依据对 Blender 的逆向分析，需要以库的形式被调用。

## 决策

**`blc` 是官方 add-on socket 的纯客户端：直接发 `{"type":"execute","code":...,"strict_json":...}`，不经过 MCP，不绑定任何 agent 宿主，以命令行形式提供。**

- Blender 端只依赖官方 add-on。`blc` 自己需要的 Blender 端逻辑（`info`、截图、渲染、图片暂存区）是随包的 Python 文本，每次经 `execute` 发送，Blender 上不装额外 add-on。
- 通用工具：不含任何题材（科研示意图、动画等）的逻辑或文档。题材 skill 以后另写，建立在 `blc exec` 之上。
- 命令只做 add-on 本身不提供、又反复需要的事：实例选择、启动停止、截图和渲染取图、统一的输出与退出码。其余一律经 `blc exec`。

## 依据

- 命令行能被任何 agent 宿主调用（shell 工具人人都有），宿主插件只能服务一个宿主。
- MCP 层不增加能力：add-on 的 MCP 工具最终都是一次 `execute`。去掉这一层，少一个常驻进程，也避开 MCP 同步调用不适合长任务的问题。
- 协议很小（一请求一连接、`\0` 分帧的 JSON），客户端可以只用标准库实现，见 [ADR 2026-11-28 零依赖](2026-11-28-client-first-zero-deps.md)。

## 后果

- add-on 的协议细节（一个连接只处理一个请求、GUI 模式下大回复可能被截断等）由 `blc` 自己处理，见 [ADR 2026-11-28 数据回传](2026-11-28-data-over-socket.md)。
- add-on 升级改了协议时，`blc` 要跟着改；它没有版本协商。
