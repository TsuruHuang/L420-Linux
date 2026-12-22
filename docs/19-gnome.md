# Ubuntu 24.04 GNOME RAM

> 历史研发记录。旧编号、设备状态和操作授权仅适用于当时的测试。请从[安装说明](../INSTALL.md)或[开发指南](../DEVELOPMENT.md)开始，勿照搬旧版写盘或恢复命令。

L420 实机已进入 GNOME，用户反馈内置 Wi-Fi 连接成功。版本和核验结果见[实机记录](../evidence/gnome.json)。当前另有[按需调试层](20-debug.md)，核验时带 `--debug`。如要恢复到下文的版本，先按调试层说明撤回这一层。

| 桌面部分 | 当前来源 |
| --- | --- |
| 顶栏、活动概览、窗口切换 | Ubuntu 仓库的 GNOME Shell 46 和 Mutter 46 |
| 左侧程序栏、桌面样式、壁纸 | Ubuntu Dock、Yaru、Ubuntu 默认壁纸。快捷方式由项目配置 |
| 终端 | Ubuntu 仓库的 xterm，使用项目配置 |
| Wi-Fi 窗口、记事本、返回文字 | 项目提供的本地应用 |

在图形终端运行 `gnome-shell --version` 可查看安装的版本。左上角和键盘徽标键可打开 GNOME 活动概览。程序栏可能额外显示正在运行的窗口图标。

## 在 L420 上试用

默认启动仍是 UOS。安排好本次重启后，选 **Ubuntu 24.04 GNOME RAM**。准备软件需要一点时间。文件和网络设置只留在本次启动的内存里。不要保存重要资料，暂时不支持锁屏。使用中保持人在机器旁，接好电源。

- 这是 Ubuntu 的 GNOME Shell 46，使用 Ubuntu 模式、Yaru 外观和原版程序栏。处理器负责绘图，未验证显卡加速。左上角可查看活动概览，按 Esc 返回，Alt+Tab 切换窗口。
- 右侧 **无线网络** 窗口负责连接内置 Wi-Fi。名称和密码只在 L420 输入，使用 WPA2 个人版。连接成功表示已取得内网地址。右上角的系统菜单没有接入原厂无线组件，以专用窗口为准。
- 左侧终端里输入 `whoami` 应为 `ubuntu`。还可输入 `notes`、`wifi`、`terminal`、`deskexit` 打开记事本、唤回无线窗口、打开终端、请求退出。
- 保存临时工作后，用无线窗口的 **返回文字** 并确认，或在终端输入 `deskexit` 并确认。会话最多约一小时。看到 `ubuntu RAM $` 后先停下。确认本次重启、人在场、已接电、没有需要保留的内容之后，才输入 `exit` 并让 UOS 默认启动。
- 如 GNOME 无法启动，记录 `STOP` 后的简短提示。仍可选择轻量桌面 **Ubuntu 24.04 Desktop RAM** 或默认 UOS。每次重启均单独确认。

本轮只验证桌面外壳和本地应用，不含完整登录管理、设置中心、日历服务、中文输入法或系统网络管理。出现锁屏不可用的通知符合当前配置。SSH 默认关闭，未挂载 Ubuntu 系统盘、个人盘或 UOS 数据盘。

## GNOME 小修正版

仍选同一个 GNOME RAM 入口。Desktop RAM 沿用原版。

- 先插 USB 鼠标再开机，启动时会同时识别键盘、触控板和鼠标。当前没有启用插拔后自动重新识别。
- 点无线窗口的 × 或“关闭窗口”结束窗口程序。连接由独立的原厂程序维持。输入 `wifi` 可重新打开窗口，`deskexit` 仍需确认才会离开桌面。已连网时关闭窗口不会请求断网。如果正在发起连接，会等本次请求结束再释放后台通信。
- 终端打开时显示当前屏幕模式。输入 `screenmode` 可重看，取自 `xrandr --current` 中带星号的刷新率。修正版实机反馈为 2160×1440 约 60 Hz，拖动窗口仍有边缘上下错位，UOS 未见同样问题。
- 输入 `arrows` 后依次按四个方向，看到 `All four arrows OK` 表示终端收到了全部方向键。按 q 可提前退出。平时左右键移动命令中的光标，上下键在历史命令之间切换。空白行或没有命令记录时可能看不到变化。

Windows 复测用 `python -m lab.gnome_check --tools`。原版的模拟依据单独保留。若缺少刷新率工具，只在 Windows 运行 `python -c "from trial.gnome_tools import randr; randr(True)"` 下载并核验软件包，只有 xrandr 可执行文件进入小附件。修正附件用 `python -m scripts.gnome_host $target verify $backup --tools` 核验。若经授权撤回，先用带 `--tools` 的 `remove` 恢复 GNOME 原版，再决定是否需要恢复六项菜单。

### 怎样理解拖动时的画面

L420 直接运行 ARM64 版 Ubuntu。Windows 上的模拟器只用于装机前测试。当前 [GNOME 环境](../trial/gnome_runtime.py) 指定 `LIBGL_ALWAYS_SOFTWARE=1` 和 `GALLIUM_DRIVER=llvmpipe`，请求用处理器绘图。参见 [Mesa 对 LLVMpipe 的说明](https://docs.mesa3d.org/drivers/llvmpipe.html)。[显示配置](../trial/panel_kms.conf) 关闭了 Xorg 加速和 PageFlip，开启了 ShadowFB。[实机采样](20-debug.md)确认 Xorg 使用软件绘图，测试客户端报告 llvmpipe。未直接读取 GNOME 本身的渲染器名称或逐帧耗时。

60 Hz 意味着屏幕约每 16.7 毫秒刷新一次。绘图赶不上时可能跳帧，拖动时边缘上下错开还可能涉及把新画面送到屏幕的时机。参见 [Linux 内核的显示更新说明](https://docs.kernel.org/gpu/drm-kms.html)。单看屏幕模式无法确定掉帧、撕裂或同步情况。实机静止和移动时刷新通知均约每 16.72 毫秒一次，实际送屏时机仍待测。不能把打开 PageFlip 配置视为已经实现了同步。

## Windows 准备与复测

原厂 Hi1105 固件和无线客户端 2.9 来自已验证的 Network 附件，继续走本机 tty1 和普通用户检查。显卡沿用 KMS 的内屏配置。仅在 GNOME 入口启用 GLX，让 GNOME 通过 Mesa 在处理器上绘制窗口。桌面和消息总线以普通用户运行。未引入通用无线客户端、网络管理器和系统登录管理器。未启动系统级桌面服务。

保留配对文件、私有下载缓存、旧版本验证记录、Windows 启动备份和 `references/gnome-lab/recovery/`。后者含精简前附加菜单和八个附件，不能公开。它不包含 32 GiB 系统盘和 16 GiB 个人盘的数据。换电脑时仅复制 Git 仓库无法还原。

```powershell
python -m scripts.gnome_stage --fetch
python -m unittest discover -s tests
git diff --check
python -m lab.gnome_check
```

只在 Windows 缺少软件包时加 `--fetch`。在原工作区复测需要原签名索引和已核对的四个桌面共用附件。模拟使用无磁盘、无网卡的 ARM64 虚拟机。验证模拟内屏、GNOME、终端输入、窗口切换、模拟无线请求、正常退出和缺失 GNOME 程序时恢复文字输入。模拟不证明实机联网或性能。

## 启动与还原

在 UOS 中通过已核对的目标和原备份目录运行 `python -m scripts.gnome_host $target verify $backup`。精简前用原 `desktop` 方案核对。切换到精简版的命令使用 `install`，恢复六个入口使用 `remove`。两种写操作都需要核实当前状态、授权和可用备份，都不重启。断线禁止自动再发。

1. Windows 重建并核对精简前菜单和八个启动附件。还原时只使用已验收的 linked 版 System。
2. 核验 UOS 原厂文件、显示信息和旧附件。新建 GNOME 附件，验证菜单语法并整体切换。Desktop RAM 入口原样保留。
3. 仅移除新菜单不再引用的 `kirin-ubuntu-ram.gz`、`kirin-ubuntu-lan.gz`、`kirin-home.gz`、`kirin-system.gz`。保留两个桌面共用的 Network、Panel、Panel KMS 和 Desktop 附件。保留现有持久化镜像、三组历史副本和原厂分区。
4. 还原时先补回四个旧附件并核对，再恢复原六项菜单，最后移除 GNOME 附件并用原桌面方案复核。按文件内容校验，拒绝覆盖发生变化的文件。
