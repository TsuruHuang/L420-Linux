# GNOME 上的应用与 Mali 验证

> 历史研发记录。旧编号、设备状态和操作授权仅适用于当时的测试。请从[安装说明](../INSTALL.md)或[开发指南](../DEVELOPMENT.md)开始，勿照搬旧版写盘或恢复命令。

## 本轮范围

2026-12-16 在 L420 的 GNOME RAM 上，以普通用户通过配对的 SSH 验证。桌面直接使用 Ubuntu ARM64，当前系统根目录是内存文件系统。未挂载原厂系统盘或已验收的 System 镜像。重启会清空本次安装和文件。Windows 上保留经校验的安装包和脚本。[实测记录](../evidence/gui-trials.json)

目标是普通的日用 Ubuntu。后续要把桌面整合到已验收的持久化系统副本，在模拟中检查图形登录、权限、包管理、保存、联网和正常关机，然后才安排实机验证。内存桌面使用手动解包的依赖，包数据库并不完整，不应直接在其上执行系统升级，也不应直接覆盖已有系统镜像。

## 四个独立应用

- [官方 Linux 桌面说明](https://learn.chatgpt.com/docs/linux/linux-app)列出 Ubuntu 24.04 ARM64。官方包名为 ChatGPT，内含 Codex。实测欢迎或登录界面能显示，内置命令行能输出版本。未登录、未关联项目、未调用模型。尚未验证浏览器回调、密钥保存、系统通知和完整沙箱状态。
- 计算器、文本编辑器、字体查看器均为 Ubuntu 的 GNOME 应用。最初测试用的窗口检测程序按进程会话匹配窗口，仅读取可见状态和大小，不读窗口标题、屏幕或键盘。出现窗口只证明基础启动。
- 本轮只在用户目录和私有内存目录解包，不运行安装包的管理员脚本。应用启动器使用独立的断网环境和单独的消息服务，不会调整原厂 Wi-Fi。ChatGPT 使用独立临时配置。保留默认应用隔离设置。测试时出现过与消息总线、沙箱相关的日志，界面能打开不代表所有集成可用。
- 关闭测试窗口后，最初几次批量结束的测试进程留下已退出、待父进程回收的记录。后来给测试器增加了孤儿进程回收。持久系统需用正常的系统服务管理会话。

## Windows 复核和恢复

1. 使用[本次启动的配对方式](20-debug.md)，核对 GNOME、普通用户、内存根目录和无交换区。不要沿用上一次启动的指纹。
2. `python -m scripts.gui_stage` 验证已固定的 Ubuntu 签名索引，生成 23 包合集。Windows 私有目录 `references/gui-lab` 保存本次官方 ARM64 deb、同一发行时刻的 InRelease 和 main/binary-arm64/Packages.gz。用 `python -c "from scripts.gui_stage import split_chatgpt; split_chatgpt()"` 检查固定哈希、签名和包索引并生成分片。签名公钥来自同一 HTTPS 安装包，未执行安装脚本。更新版本时需重新审核，不自动接受最新版本。
3. 通过 `scripts.gnome_client put` 将合集、八个分片及 `probes/gnome_apps.py`、`probes/gnome_appsetup.py` 传至普通用户主目录。脚本按去掉 gnome_ 前缀的名称加短横线和 SHA256 前 12 位命名。只用新文件名，逐项核对完整哈希。依次向 python3 -ISB 传安装脚本和启动脚本的绝对路径。仅在新启动中执行一次，已存在则停止。
4. 通过应用列表打开，或运行 `python3 -ISB 启动脚本路径 run calc`。其他代号为 `edit`、`fonts`、`chat`。实机复测用 `probes/gnome_appcheck.py`，参数为启动脚本的绝对路径和应用代号。只关闭本次测试进程。

## 原厂库

UOS 普通账号只读导出，不采集用户文件。Windows 用 `scripts.mali_collect` 比对之前记录的 Mali 和厂商基础库哈希、原厂 Wayland 包及三个私有接口。另带 `--companions` 保存 31 个图形相关库名和 11 个软件包文件记录，按内容去重。未复制整个 UOS。配套文件仅作研究和恢复，不全量加载。

`python -c "from scripts.mali_collect import trial_bundle; trial_bundle()"` 生成五文件包，额外包含原厂 Wayland 需要的 libffi.so.6。单独进程运行 `probes/gnome_mali.py`，独立设置 LD_LIBRARY_PATH，禁用内存转储。不要改全局链接、替换系统 Mesa、预加载到正在运行的 GNOME 或在原厂分区上操作。

## 回到 Ubuntu 后的结果

重新核对身份后，在同一次 GNOME RAM 启动中复核如下。

- 四个应用已从 Windows 的缓存恢复。GLib 识别四个启动项，四个窗口都再次显示。ChatGPT 报告缺少系统消息服务套接字，测试器没有匹配到渲染子进程，无法据此核实沙箱状态。没有传入关闭沙箱的选项。
- 五个厂商文件单独放入 `/home/ubuntu/kirin-mali`。OpenCL 选择 GPU 设备并确认名称含 Mali，写入读回 1024 字节。进一步在设备上编译运行绘图程序，计算 800×450 个像素，校验两个角点和色彩分布，读回 PPM 并通过独立 Tk 窗口显示。Windows 收回的文件与 L420 的 SHA256 一致，私有目录 `references/gui-lab/mali-test.png` 为无损转换。这条路径仍经过内存复制和软件桌面。
- 指定当前 X11 显示和不指定显示的两次默认 EGL 初始化均返回 0x3001。驱动报告 GBM 和 Wayland 平台，未列出 X11 平台。仅本次 EGL 跟踪中未观察到对两个 DRM 设备的访问被拒，不能用 Vulkan 结果直接解释 EGL。
- Vulkan 的进程专用描述文件只指定本机 libmali。Ubuntu vkcube 选出 Mali-G78，创建设备阶段失败。独立的无窗口队列测试同样在创建设备时返回 -4。只跟踪该测试进程对四个图形设备的打开和访问，在 card0 和 renderD128 均观察到 EACCES，mali0 打开成功。此后 OpenCL 依然通过。是否仅受权限限制尚未证明。
- `vulkaninfo` 配原厂 Wayland 时缺新版 `wl_proxy_marshal_flags`，改配 Ubuntu Wayland 时厂商库缺 `wl_proxy_unref`。两套库不能全局混用。

下一步在模拟里先验证只向图形会话分配渲染节点，再用同一测试对照前后结果。保留 X11，单独验证 GBM 或 Wayland，确认真实送屏和撕裂改善后再考虑更改默认桌面。Wi-Fi 的持久化以本机凭据保护为前提，不将无线密码写入 Windows 或启动附件。
