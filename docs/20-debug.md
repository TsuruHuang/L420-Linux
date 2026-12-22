# GNOME RAM 内持续调试

> 历史研发记录。旧编号、设备状态和操作授权仅适用于当时的测试。请从[安装说明](../INSTALL.md)或[开发指南](../DEVELOPMENT.md)开始，勿照搬旧版写盘或恢复命令。

## 本机开启与结束

1. 开机前插好 USB 鼠标。选择 **Ubuntu 24.04 GNOME RAM**，用右侧窗口连接 Wi-Fi。
2. 点左侧终端，输入 `debug` 并回车。保持这个终端开着。它会显示本机地址和一串以 SHA256 开头的指纹，供 Windows 核对正在连接的是这次启动的机器。只需对照，别把密码贴到聊天中。
3. 可最小化此窗口，另开终端工作。调试开启期间桌面不会因为运行满一小时而自动退出。桌面管理程序在调试中持续重置一小时计时，停止调试后恢复计时。临时文件在本次启动的内存里。
4. 在原调试终端按回车结束 SSH。关闭该窗口、无线地址消失或退出桌面也会结束监听。关闭连接不会清理手动放到内存里的文件或所有后台程序。
5. 正常返回文字后，输入 `gui` 可以在同一次启动中重新请求 GNOME，保留内存中的个人目录和已连接的原厂无线。若需要远程调试，重新在图形终端运行 `debug`。输入 `exit` 才会重启，重启前单独确认。

## 能力与范围

SSH 是通过局域网进入 Ubuntu 终端的服务，SFTP 用于文件传输。连接使用已配对 Windows 的地址和密钥，登录为 ubuntu。可执行普通用户命令、传入 Windows 上核对过的程序、连接本次桌面和采样。无远程密码、管理员登录、网络转发或 SSH 自动启动。用户退出桌面后，测试服务不会随 UOS 启动。

Windows 下载及核验，L420 只用局域网。实机上仍只运行审查过的命令。操作开始前核实当前运行的是 GNOME RAM，避开原厂分区、持久化磁盘、用户凭据和原始按键。先在内存目录中运行独立小程序，再考虑改启动层。重启会清空内存工作，重要源码和脱敏结果保留在 Windows。驱动、启动管理和管理员改动仍可能需要重新部署。

## Windows 连接

在项目根目录运行。首次使用 `identify` 只读取指定机器的临时主机公钥，默认地址沿用上次 Ubuntu 连接，也可用 `--address` 指定现场确认的内网地址。必须将完整指纹与 L420 屏幕比对，收到现场确认后将其设为本次会话的 `$pin`。每次重新启动都要重新核对。不能覆盖持久化 System 的主机记录。

```powershell
python -m scripts.gnome_client identify
python -m scripts.gnome_client sample --fingerprint $pin
python -m scripts.gnome_client exec --fingerprint $pin --command 'id -u'
python -m scripts.gnome_client shell --fingerprint $pin
```

本轮已经现场核对。Windows 私有缓存单独保留了这次启动的公开指纹。同一次启动继续时可用以下命令，身份不一致会在登录前停止，不能用新扫描值自动替代。断线先确认现场结果，若仅关闭了监听，在原桌面重开 `debug` 即可。

```powershell
$pin = (Get-Content -LiteralPath references/network/gnome-work/verified-session.txt -Raw).Trim()
python -m scripts.gnome_client exec --fingerprint $pin --command 'id -u && gnome-shell --version && findmnt -nro FSTYPE /'
```

`put` 和 `get` 搭配 `--name` 传一个文件。Windows 使用项目私有目录 `trial.network_build.DIR` 下的 `gnome-work`，Ubuntu 使用 `/home/ubuntu`。传输前选未占用的新文件名。若状态不明，先确认结果，不自动重试。

`sample` 报告当前显示模式、GNOME 实际加载的部分库和同一显示器上测试客户端所用的绘图程序。后者强制走与 GNOME 相同的软件绘图配置，不能代替对 GNOME 本身的观察。另有 6 次一秒 CPU 采样，100% 代表占满一个核心。该报告不读窗口画面、密码、网络名称或键盘内容。无法仅靠这些数字证明物理屏幕的垂直同步状态。

## 2026-12-16 实机

用户进入 GNOME RAM、连接 Wi-Fi 并现场比对指纹。首次命令成功，下一次连接前监听不可用，原因未确定。用户在 Ubuntu 内重新开启后，同一指纹下连续执行命令、传入程序、验证文件、打开测试窗口并传回文件。往返 SHA256 完全一致。普通用户编号 1000，根目录位于内存，交换区无条目。未再切换系统。见[实测记录](../evidence/gnome.json)的 `debug.hardware`。

| 项目 | 静止 | 窗口移动 |
| --- | --- | --- |
| X Present 通知间隔中位数 | 16.718 ms | 16.719 ms |
| 120 个间隔中的计数跳号 | 0 | 0 |
| GNOME Shell 平均 CPU 占用 | 0% | 83.3% |
| Xorg 平均 CPU 占用 | 0% | 18.5% |

[移动测试](../probes/gnome_motion.py)每次用约 6 秒发出 360 次位置请求。CPU 静止取 6 个样本，移动取两轮各 5 个样本，每个约 1 秒。第二轮启动约 2 秒后同步运行[刷新通知测试](../probes/gnome_present.py)。通知间隔按 [XCB Present](https://xcb.freedesktop.org/manual/present_8h_source.html) 的完成事件时间戳计算。位置请求数、通知计数都不能当作桌面实际提交的帧数。

实机模式为 2160×1440，60.00 Hz。GNOME Shell 加载 libLLVM、libgallium、libmutter。测试客户端报告 llvmpipe。Xorg 使用 DRISWRAST 软件绘图、开启 ShadowFB，禁用加速和 PageFlip。普通用户对 /dev/mali0 有读写权限，本轮没有打开该设备或验证 Mali 绘图。无法据此断定 GPU 过载。下一步优先查一帧何时完成、何时送屏，再用独立程序验证原厂绘图库，保留当前桌面和系统 Mesa。

## 核验与撤回

`python -m lab.gnome_check --debug` 仅在无盘、无网卡的虚拟机中临时启用本机回环。配对和未配对的测试密钥只在虚拟机内创建。验证默认不监听、拒绝不匹配的密钥、普通用户登录、SFTP 文件往返、软件绘图采样、关闭监听、回到文字和识别 gui 命令。测试脚本不进实机。

Windows 通过 UOS 核验当前版本用 `python -m scripts.gnome_host $target verify $backup --debug`。如获准撤回这一层，用相同参数将 `verify` 改为 `remove`，只撤回调试附件并复核上版 GNOME。其余层见[桌面记录](19-gnome.md)。
