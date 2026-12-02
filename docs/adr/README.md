# 架构决策记录

文件名 `YYYY-MM-DD-<slug>.md`，日期为决定被接受的日期，不编号。已接受的 ADR 不改写；改变决定时新增一篇，并把旧的标为“已被 … 取代”。

| 日期 | 决定 |
|---|---|
| 2026-11-28 | [直连官方 add-on 的 socket，不经过 MCP，不做宿主插件](2026-11-28-direct-addon-socket.md) |
| 2026-11-28 | [客户端优先、零运行时依赖、平台无关](2026-11-28-client-first-zero-deps.md) |
| 2026-11-28 | [数据经 socket 回传，图片分块取回，不向 Blender 传宿主路径](2026-11-28-data-over-socket.md) |
| 2026-11-28 | [按会话选择实例，不设全局默认；隐式 `local` 的边界](2026-11-28-per-session-instance.md) |
| 2026-11-28 | [跨机器只走 SSH 端口转发，blc 不做认证](2026-11-28-ssh-forwarding-only.md) |
| 2026-11-28 | [输出、退出码与超时契约；结果未知时不重试](2026-11-28-output-exit-timeout-contract.md) |
| 2026-11-28 | [实例启停由配置里的 `launch` 命令驱动](2026-11-28-launch-driven-start-stop.md) |
| 2026-11-28 | [GUI 实例上的渲染不阻塞界面](2026-11-28-gui-render-non-blocking.md) |
| 2026-11-28 | [`exec` 的大结果也分块取回](2026-11-28-chunked-exec-results.md) |
| 2026-11-28 | [长任务交给 Blender 自带的后台任务，不做通用异步机制](2026-11-28-long-work-uses-blender-jobs.md) |
| 2026-11-28 | [实例无响应时，`stop` 报告 pid，由调用者结束进程](2026-11-28-unresponsive-stop.md) |
| 2026-12-02 | [通过 DSH 代理写入 SQLite 状态](2026-12-02-sqlite-write-broker.md) |
