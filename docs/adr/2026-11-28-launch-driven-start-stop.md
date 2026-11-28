# ADR 2026-11-28：实例启停由配置里的 `launch` 命令驱动

状态：已接受。

## 背景

agent 常需要一个干净的 Blender：没开就拉起来，用完关掉。Blender 可以有窗口，也可以无头（`-b --command blender_mcp`）；可能在本机，也可能是 WSL 里调用的 Windows 程序。add-on 的端口在两种模式下来源不同：无头实例由命令行 `--port` 决定；有窗口实例读 add-on 偏好（默认 9876），偏好 Auto Start 默认开启。

## 决策

**实例配置可选 `launch`：启动 Blender 的完整 argv。有窗口还是无头、在哪个平台，全部由这条命令决定，代码里没有模式或平台判断。** 唯一的平台差异是让子进程脱离 `blc`：POSIX 上 `start_new_session=True`，Windows 上 `DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP`；标准输入输出都接到空设备。

**`blc start NAME`**

- 端口已能连上时报错，不重复启动。
- 后台运行 `launch`，等到端口能连上且 `info` 有完整回复才返回；启动的进程提前退出或等待超时则报错。
- 在 `state.db` 记下实例名、Blender 自报的 pid（`os.getpid()`，在 WSL 里调用 Windows 程序时它与 `Popen` 拿到的 pid 不同）、launch、地址、启动时间和发起的会话。

**`blc stop NAME`**

- 只停 `state.db` 里记录为 `blc` 启动、且 `info` 报告的 pid 与记录一致的实例；其他情况报错，不发退出代码。
- 先查 `bpy.data.is_dirty`，有未保存改动就拒绝，`--force` 才继续。
- 发 `import os; os._exit(0)`。连接被重置或收到 EOF 都视为成功（实测客户端收到 0 字节后是 `ConnectionResetError`），再确认端口不再接受连接，然后删除记录。

**有窗口实例的端口**：可以在 `launch` 里用 `--python-expr` 临时改 add-on 偏好里的端口，从而同时运行多个有窗口实例：

```toml
[instances.gui2]
host = "127.0.0.1"
port = 9879
launch = ["blender", "--python-expr",
          "import bpy; next(a.preferences for a in bpy.context.preferences.addons if a.module.endswith('.mcp')).port = 9879"]
```

不改端口时，有窗口实例用偏好里的端口，配置只能照抄；同一端口同时只能有一个有窗口实例。

## 依据

2026-11-28 在 Windows Blender 5.2.1（add-on v1.0.0）上实测，并对照源码：

- add-on 在注册时按偏好的延迟登记自动启动 timer，timer 触发时才读取端口。`--python-expr` 在这之前执行，所以改动生效。三次独立启动都在 9879 监听，同时已有的 9876 实例不受影响；从启动到端口可连 4.5–6.5 s。
- 改端口后 `preferences.is_dirty` 仍为 False；正常退出一次、`os._exit` 两次之后，`userpref.blend` 的 sha256 都没有变化。
- 无头实例冷启动到端口可连 2.4–3.4 s（8 次）。
- `os._exit(0)` 后客户端读到 0 字节并收到 RST；无头实例约 70 ms、有窗口实例约 0.5 s 后端口拒绝连接。
- 从 WSL 用 `start_new_session=True` 和空设备启动、Windows Python 用 `CREATE_NO_WINDOW` 或 `DETACHED_PROCESS` 启动，父进程退出后 Blender 都继续运行，没有弹出控制台窗口。

- **端口冲突不会报错。** add-on 在 Windows 上监听时设了 `SO_REUSEADDR`。实测已有实例占着 9876 时，再启动一个同端口的有窗口实例，它的服务照样报告运行中，`netstat` 同时列出两个进程在 `127.0.0.1:9876` 监听。所以不能靠 bind 失败发现冲突：`start` 必须在启动前先确认端口没人接，`start` 完成和 `stop` 之前都用 `info` 的 pid 确认连上的是哪个进程。

只停 `blc` 启动的实例，是为了不误关用户自己开的 Blender；pid 比对防止记录过期、或同一端口上有另一个 Blender 时误关。

## 后果

- **`is_dirty` 只反映经过撤销栈的改动。** 实测在有窗口和无头实例上，脚本直接改 `bpy.data`（例如移动物体）后 `is_dirty` 仍为 False，执行 `bpy.ops.ed.undo_push()` 之后才变为 True。`blc exec` 做的改动通常不会让 `stop` 拒绝；skill 里要写明，需要保留的结果先保存再 `stop`。
- 用 `--python-expr` 改端口的会话里，如果用户又改了别的偏好，Blender 退出时自动保存偏好会把临时端口一起写进 `userpref.blend`。
- 不做隐藏桌面上的有窗口实例（需要 Win32 原生辅助程序）和多实例自动分配端口。
