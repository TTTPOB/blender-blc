# ADR 2026-11-28：客户端优先、零运行时依赖、平台无关

状态：已接受。

## 背景

`blc` 会在 WSL、原生 Windows、Linux、macOS 上运行，Blender 可能在同一台机器、同一台机器的另一侧（WSL 连 Windows），或经 SSH 转发的另一台机器上。安装要轻，不能因为装一个客户端去拉一串依赖。

## 决策

- **运行时只用 Python 3.11+ 标准库**：`pyproject.toml` 里 `dependencies = []`。命令行用 argparse，配置用 `tomllib`，会话状态用 `sqlite3`，传输用 `socket`。开发依赖（pytest 等）不受限制。
- **代码里没有平台或环境特判**：不判断 WSL，不调用 `wslpath`，不假设 `blc` 与 Blender 共享文件系统。唯一按平台区分的是配置、cache、state 三个目录的位置（Windows 用 `%APPDATA%`、`%LOCALAPPDATA%`，其余用 XDG）。启动 Blender 的命令由用户在配置里写完整 argv，见 ADR 2026-11-28 实例启停。
- **用 uv 管理和构建**，发布 wheel。验收时在源码树外的干净环境里用 `--no-deps` 安装 wheel，跑 `--help`、对假服务端的 `exec` 和取图、`setup skill`（同 scansci ADR 0008 的做法）。

## 依据

- 客户端的全部工作是开 TCP 连接、读写 JSON、写文件，标准库足够；第三方依赖只会增加安装失败和版本冲突的机会。
- Click 带来的便利（子命令、帮助）argparse 也有；输出契约要求用法错误也输出 JSON（见 ADR 2026-11-28 输出契约），两者都需要定制。
- 平台特判会让同一份配置在不同机器上行为不同。把差异放进用户写的 `launch` 命令里，代码只有一条路径。

## 后果

- `--no-deps` 装 wheel 的冒烟测试可以直接证明零依赖成立。
- 不能用 `httpx`、`platformdirs` 之类的便利库；目录规则自己写，范围很小。
