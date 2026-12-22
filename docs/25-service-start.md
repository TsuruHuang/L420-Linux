# Ubuntu 首个服务为什么会停住

> 历史研发记录。旧编号、设备状态和操作授权仅适用于当时的测试。请从[安装说明](../INSTALL.md)或[开发指南](../DEVELOPMENT.md)开始，勿照搬旧版写盘或恢复命令。

2026-12-17。前半部分记录 24.04 的早期诊断。文末是后续 22.04 模拟和 L420 实机结果。

## 已经定位到哪一步

在 L420 的内存检查里，Ubuntu 的系统服务管理程序 systemd 已经运行。它只需要启动一个小程序，在内存里创建空文件。两次间隔 25 秒的照片采样里，文件都未出现。管理程序停在创建子进程的 `_do_fork`，另一个名为 systemd 的进程停在执行新程序前的检查 `access_verify`。后者的调用栈包括 `hook_bprm_set_creds`、`security_bprm_set_creds` 和 `prepare_binprm`。见[实机摘要](../evidence/l420-desktop.json)和[采样代码](../trial/l420_watch.py)。

内存检查没有接入两个 Ubuntu 卷，也没有启动桌面和无线助手。完整桌面首次启动只拍到了最后几条成功消息，没有采集调用栈，不能确认两次停顿完全相同。[首次启动与恢复记录](24-noble-desktop.md)。

## 隔离模拟的对照

Windows 运行 `python -m lab.l420_spawn_check`。两组 ARM64 虚拟机都只启动同一项测试服务，使用通用 Ubuntu 内核，无网卡。第一组无盘，第二组只读接入核验过的官方安装层，写入留在内存。第二组没有启动完整图形登录。模拟程序只在虚拟机中采集进程创建和成功执行事件。

| 用户空间来源 | systemd | libc6 | 测试服务 |
| --- | --- | --- | --- |
| 内存检查包 | 255.4-1ubuntu8.19 | 2.39-0ubuntu8.13 | 已创建标记 |
| Ubuntu Desktop 24.04.5 默认安装源及中文层 | 255.4-1ubuntu8.17 | 2.39-0ubuntu8.8 | 已创建标记 |

两组均见 1 号进程 systemd 创建子进程。该子进程先通过已打开的文件运行程序，随后同一进程执行 `/usr/bin/touch`。按第一次事件中的文件编号回查 1 号进程，指向 `/usr/lib/systemd/systemd-executor`。这是 Ubuntu 的启动助手。模拟证明两版的正常启动顺序，不能观测原厂内核的检查逻辑。

[模拟代码](../lab/l420_spawn_check.py)的 LF 源码 SHA-256 为 `50ef85d6eb7151ac4feb1b1fc9c505f5c240c31834d1f0b573fb109cf726c603`。内存检查附件和参数的组合摘要为 `fa14b2a3138d578e83b853ff6356728fde632fc42796d408b039baa754a151cb`。安装源记录见[桌面核验](../evidence/noble-desktop.json)。

## 为什么会连带影响登录

[systemd 255.4 的启动代码](https://github.com/systemd/systemd/blob/v255.4/src/core/execute.c#L372-L416)与[架构说明](https://github.com/systemd/systemd/blob/v255.4/docs/ARCHITECTURE.md#L184-L199)表明，启动助手时使用 `posix_spawn`。[glibc 2.39](https://github.com/bminor/glibc/blob/release/2.39/master/sysdeps/unix/sysv/linux/spawni.c#L27-L47)使用 `CLONE_VFORK`，父进程会等子进程切换到新程序或退出。可对照 Linux 5.4 的[父进程等待](https://github.com/torvalds/linux/blob/v5.4/kernel/fork.c#L2243-L2260)和[执行前检查](https://github.com/torvalds/linux/blob/v5.4/fs/exec.c#L1480-L1496)。

最符合两条实机等待栈的解释是，子进程在切换到助手之前被原厂程序检查卡住，导致 1 号进程也无法继续调度其他服务。这能解释为什么连文字登录和常规重启请求也可能没有响应。实机照片没有给出具体文件名、父子关系、创建参数、检查的等待对象或最终结果。尚无证据说明签名被拒绝，或等待必然持续到关机。

旧持久桌面用项目自己的启动程序安排登录和桌面，未走上述 systemd 服务启动流程。原厂 UOS 实测为 systemd 241，[该版本上游代码](https://github.com/systemd/systemd/blob/v241/src/core/execute.c#L3399-L3418)使用普通 `fork`，不要求父进程同步等到子进程切换程序。没有逐项核对 UOS 的发行版补丁，不能由此断言旧版本就能解决问题。

原厂 `deepin-elf-verify` 服务在 UOS 中排在基础服务之后。仅凭该服务在 Ubuntu 中缺席，无法解释 UOS 如何成功启动最早的服务。[开发者模式与 sudo 已确认](07-boot.md)，它们说明登录 UOS 后可获得管理员权限，不能说明另一套系统刚开机时的内核检查已经完成。

## 下一步需要什么证据

保持可写启动暂停。优先查对应原厂内核版本公开或厂商提供的验证接口、启动依赖与诊断信息。若仍需实机对照，另行确认后只用内存测试，核对同版启动助手的身份、父子关系、等待时长及允许读取的原厂检查结果。仅看到父进程打开助手文件仍不足以证明具体阻塞对象。保留独立返回入口，不改安全策略。先验证服务完成和安全退出，才考虑可写桌面测试。

## 下一轮用 Ubuntu 22.04 做内存对照

本轮优先评估 22.04 桌面，再评估 24.04。UOS 使用 241，[Ubuntu 22.04 ARM64](https://packages.ubuntu.com/jammy/systemd) 使用 249。[249.11 上游代码](https://github.com/systemd/systemd/blob/v249.11/src/core/execute.c#L4356)仍用普通 `fork`。先用完整配套的 22.04 基础系统对照，不混装 241 或 249 到 24.04。更换基础系统也会更换程序库等组件，即使成功，也不能单独确定故障原因或证明图形登录可用。

### Windows 下载清单

- 内存对照下载 [ubuntu-22.04-server-cloudimg-arm64-root.tar.xz](https://cloud-images.ubuntu.com/releases/jammy/release-20261213/ubuntu-22.04-server-cloudimg-arm64-root.tar.xz)，保留原名，不解压。项目内目标目录为 `references/jammy/release-20261213/`。本轮基础包用于测试服务启动。
- 预期长度 405244364 字节，SHA-256 为 `b502c448cfb804293652fd415499d0e70824a10f1c468d1b1739a3691e9d2c41`。固定[官方发布批次](https://cloud-images.ubuntu.com/releases/jammy/release-20261213/)。若批次下架，重新选定同批 ARM64 包及清单并验签，不混用滚动目录的文件。
- 已在该目录保存 `SHA256SUMS`、`SHA256SUMS.gpg` 和 `ubuntu-22.04-server-cloudimg-arm64-root.manifest`。已用现有 `references/p3/cloud.gpg`、`trial.build.SIGNER` 和 `scripts.verify_inputs.check_signature` 验签，并核对 manifest 摘要。清单含 systemd 249.11-0ubuntu3.23 和 Python 3.10.6-1~22.04.1。已验签并复核本地压缩包摘要。不要提交缓存。

### 可并行预下载的桌面文件

- [Ubuntu 22.04.5 ARM64 预装桌面](https://cdimage.ubuntu.com/ubuntu/releases/22.04.5/release/ubuntu-22.04.5-preinstalled-desktop-arm64+raspi.img.xz)或[清华镜像](https://mirrors.tuna.tsinghua.edu.cn/ubuntu-cdimage/ubuntu/releases/22.04.5/release/ubuntu-22.04.5-preinstalled-desktop-arm64+raspi.img.xz)二选一。保留文件名，放到 `references/jammy/desktop-22.04.5/`，不解压、不刷盘。文件 2361375388 字节，SHA-256 为 `74764944dd4a96bdddd30cf1ffc133ecbe5ebb1d1f2eaa34cd5f8fbb57211c86`。
- 已保存官方 SHA256SUMS、签名和软件清单。用 `references/cdimage.gpg` 和 `scripts.verify_inputs.CD` 验签通过。签名覆盖镜像摘要，未覆盖单独的 manifest。使用前重新验签并核对镜像，在隔离环境只读核对内部包信息。外部清单列出 ubuntu-desktop、GNOME Shell 42.9、GDM、Ubuntu 会话、设置、程序栏、终端、文件管理器与 systemd 249.11-0ubuntu3.12。主体已通过核验。
- [官方发行目录](https://cdimage.ubuntu.com/ubuntu/releases/22.04.5/release/)所列 ARM64 桌面为树莓派预装镜像。仅作为后续隔离模拟与通用桌面文件的候选来源。禁止直接写入 L420，禁止移植树莓派启动链、内核、固件、无线、硬件配置和首次启动脚本。先评估硬件依赖与软件版本差异，不混拷到基础包或 24.04。若适配成本过高，改用官方 ARM64 软件仓库补齐桌面依赖。预下载不代表选定最终系统或授权部署。

### 试验范围与验收

1. 仅按需读 `trial/build.py`、`trial/l420_watch_build.py`、`trial/l420_watch.py` 和 `lab/l420_watch_check.py`。独立生成 249 测试包，保留 255 原件。检查 Python 3.10 兼容性和运行所需工具。两版均用同一项在内存中创建空文件的服务，保持独立观察和返回方式。
2. 先做 Windows 隔离模拟，无网卡、无硬盘，核对服务完成、未完成时仍能独立返回。不要对 249 套用 `lab/l420_spawn_check.py` 中针对 255 助手路径的断言。模拟通过后再确认实机附件、菜单变更和本次重启。不要挂载双盘、启动无线或改变原厂验证设置。
3. 对比标记、父子关系、等待位置、时间和返回结果。父进程继续运行仍需确认服务本身完成。若仍停在相同检查，优先查原厂验证依赖。若通过，再评估 24.04 兼容方案，不能自动切换长期目标或进入可写启动。

## 22.04 验证结果 · 2026-12-17

Windows 运行 `python -m scripts.jammy_media`，两份主体均匹配上文锁定的长度、SHA-256 和官方签名清单。基础包 manifest 也通过校验。只读解析桌面镜像第二分区的 dpkg 数据库，共 1,702 个已安装包。ubuntu-desktop 1.481.3、GNOME Shell 42.9、GDM 42、Ubuntu 会话齐备。ubuntu-desktop-raspi 直接依赖 flash-kernel、rpi-eeprom、树莓派库、专用设置和通用无线客户端。桌面为 systemd 249.11-0ubuntu3.12 和 libc6 2.35-0ubuntu3.8。后续优先评估从 Ubuntu ARM64 仓库在配套基础系统上安装桌面，避免导入树莓派硬件栈或拼接两个版本的系统库。

`python -m lab.jammy_check` 在 Windows 上以通用 ARM64 内核、无盘、无网卡验证。只用公共解包工具展开裁掉缓存和非必需文件的 22.04 系统。切换根目录前先核对绝对链接 /sbin/init 的目标，防止错误地在解包环境查找。启动后实际使用 systemd 249.11-0ubuntu3.23、libc6 2.35-0ubuntu3.19，Python 3.10 观察程序正常。通用模拟内核报告 autofs4 模块查询失败，未阻止测试服务完成。

| 隔离模拟 | 观察结果 | 独立回车返回 |
| --- | --- | --- |
| 实机候选包 | 第 12 秒已有 /run/child-ok | 通过 |
| 仅模拟机记录执行顺序 | systemd 创建子进程，直接执行 /usr/bin/touch，未见 255 的助手 | 通过 |
| 仅模拟机让服务休眠 300 秒 | 第 12、37 秒均无标记，能看到父进程 1 和休眠中的子进程 | 通过 |
| 仅模拟机让服务报告失败 | 屏幕明确报告失败，两次均无标记 | 通过 |

休眠对照只验证观察和返回通道，未模拟原厂内核等待。WAITING 只代表没有成功标记，结合失败行、父子进程及等待位置判断。跟踪和故障注入仅在 lab 中生成。实机包 161,553,274 字节，参数与包连接后的 SHA-256 为 `d56e6492dea1bd8b5881b401720ded8af22180b3bae5f7c78de1c50bd336737a`。独立第五项仅装入 kirin-jammy.gz 和原厂内核。Windows 预演 `python -m scripts.jammy_host plan`。获准回退时用该模块的 remove 操作，仅在全部摘要吻合时复原原先 5,758 字节菜单并删除本次附件。禁止调用旧版第四项的删除路径。

### L420D 实机

已通过 UOS 下的 SSH 添加第五项并读回核验。原有四项保留，启动分区剩余 701,452,288 字节。用户更正现场读数为 **KIRIN CHILD STARTED**，并看到 **KIRIN RAM ONLY**。这说明 22.04 测试服务在原厂内核下创建了文件，独立观察程序仍能响应。返回后通过 SSH 确认 UOS 从原厂 Roota 启动，内置无线已连接，原厂验证服务运行正常。未测量完成时间和实际执行链，未采到实机跟踪。旧 255 与本次 249 还存在程序库和基础包差异，无法确定唯一原因。见[摘要与源码版本](../evidence/jammy.json)。

桌面模拟结果见下节。两份外部清单去掉 snap 项和架构后缀后有 500 个同名包，其中 233 个版本不同。这个计数仅用于估算，桌面外部清单不在签名范围内。不要把 22.04 的旧桌面库拷到基础包。下一阶段保持模拟优先。原厂无线、重连、持久化、软件安装、Codex 和后台 Agent 均未在 22.04 验收。

### 22.04.5 桌面只读模拟

`python -m lab.jammy_desktop` 只在 Windows 项目目录中临时解出第二分区，使用无网卡 ARM64 虚拟机。QEMU 和客机均以只读方式访问，ext4 禁止日志回放，所有改动落在内存。只取 Ubuntu 桌面系统，独立使用已核验的通用模拟内核和虚拟显示，未运行树莓派启动链。隔离首次配置、安装向导、树莓派固件更新和通用无线客户端，设置软件绘图，创建一次性本地普通账户。仅验证这种配置，未验证原始向导。

第一次发现预装源会自行创建 /swapfile，内存层无法启用该交换文件。第二次在临时层明确屏蔽 mkswap.service 与 swapfile.swap，确认文件未创建且交换列表为空。两次均见 SSSD 相关的服务依赖提示，本地账户可登录，未验证企业目录账户。后台测试使用休眠进程，只验证桌面会话中用户服务的存活，不代表 Codex 或长期 Agent 已经运行。

两次均经图形登录进入 ubuntu:GNOME，Wayland 会话激活，图形帧检查通过。普通用户文件在同次登录中读回，用户服务在 55 秒后仍在运行，系统正常关机。未验证跨重启保留文件。

### 从 22.04 官方基础系统构建完整桌面

按用户选择，后续以已核验的 Jammy ARM64 云基础系统和 Ubuntu 官方仓库为准。树莓派镜像仅供对照。Windows 端的 [jammy_archive.py](../scripts/jammy_archive.py) 验证 Ubuntu Archive 签名、发行版、12 份 ARM64 索引的长度和 SHA-256，再按索引验证每个 deb。下载可以换镜像站，签名和摘要始终以 Ubuntu 官方为准。重现历史测试须保留本机缓存。快照复测不等于已更新到最新安全修复。

[离线模拟](../lab/jammy_apt.py)让 Jammy 自带的 APT 计算依赖。命令为 `python -m lab.jammy_apt plan` 和 `python -m lab.jammy_apt build apt-目录名`，也可直接运行 `python -m lab.jammy_apt build`。两次独立求解得到相同的 1,145 个包，共 682,614,718 字节。选用 ubuntu-desktop 默认推荐包，额外包含简体中文、GNOME 中文包、Noto CJK、拼音输入法。Firefox 依赖另行获取 Snap，暂缓。tree 留作登录后离线安装测试。未引入树莓派内核、固件或配置。保留基础包的云系统来源与现有软件，停用 cloud-init。这是组合安装，不走 Ubuntu 图形安装向导。

虚拟机无网卡，Windows 新建 9 GiB 测试盘，其中系统和个人文件分别使用 7 GiB 和 512 MiB 的 ext4 镜像。仅模拟使用，容量与实机不同。初次试装发现挂入虚拟设备目录后缺少 dev/pts，已在模拟机内创建挂载点并改用全新测试盘。软件包安装期间阻止服务自启，关闭通用无线客户端和交换文件。严禁将模拟盘、临时用户、测试脚本或模拟机配置上机。保留两份实机镜像与回退系统。

### 模拟安装和关机中的差异

第二次试装已配置 1,144 个包。安装后首次退出遇到系统目录占用，且 BusyBox 中的 dpkg 不支持完整审计。已让进度进程先离开系统目录、显式调用 /usr/bin/dpkg 并检查退出状态。仅在新建的模拟盘副本上执行 `recheck-copy`，普通挂载后通过 apt-get check、dpkg --audit、卸载及三卷 e2fsck -fn。未从头重复整轮安装，未确定唯一占用进程。外层卷报告可选的文件布局优化，未执行优化，检查返回零。

本机再测可运行 `python -m lab.jammy_persistent build-recheck-epyf7jbs`。脚本复制已验收的构建盘，首次启动才提供模拟内核模块与已核验的 ARM64 Codex 包。两次启动均移除原始安装介质，使用模拟机的一次性登录。以下差异需要在 L420 适配中单独处理。

- Jammy 的 /sbin/init 是指向 /lib/systemd/systemd 的绝对链接，须在目标系统内部检查。无线程序在包数据库中登记为 /sbin/wpa_supplicant，已按此路径禁止执行，同时屏蔽对应服务。未启动通用无线客户端。
- 实测 systemd 249 退出时外层卷留在 /oldroot/run/initramfs/host。原 24.04 模拟脚本在 /host 查找失败。新模拟脚本先检查来源、文件系统和专用标记，再移动挂载点，卸载系统与个人盘，解除关联、检查两个镜像，再卸载并检查外层盘。不能把该模拟机路径直接套用到 L420。
- 首组跨重启测试已通过，但内核模块加载和多路径存储服务报错。第二组仅给虚拟机装入匹配的 6.8.0-155-generic 模块，两个服务均正常。保留云基础系统已有的 LXD 等软件，存在 SSSD 企业账户依赖提示，安装 tree 时提示无法列出可用内核版本。未测试企业账户或内核升级。

### 最终模拟结果

见[版本和核验摘要](../evidence/jammy-apt.json)。补齐虚拟机模块后，两次普通用户口令登录均进入 ubuntu:GNOME Wayland，软件绘图，systemctl --failed 均为零。首次登录由系统管理权限的测试服务用本地缓存安装 tree 2.0.2，普通用户可执行。第二次读回系统标记和个人文件，tree 仍可运行。两次确认文件管理器服务、中文环境与字体，首次截图可见文件，第二次截图前景为 Ubuntu Pro 欢迎向导。未操作拼音输入或完成向导。两个会话结束后都正常关机，三卷离线检查通过。

普通用户两次运行 Git 2.34.1、Codex CLI 0.178.0 帮助和隔离命令，Python 运算均返回 42。首次试验缺少 CODEX_HOME 目录，已修正。用 sleep 进程验证用户服务在第二次登录后自启，未测试长期运行、退出账户后继续运行、联网、账号授权或实际模型调用。仍须独立验证原厂内核及真实设备。
