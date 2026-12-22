# 03 · 官方材料、恢复与内核来源

> 历史研发记录。旧编号、设备状态和操作授权仅适用于当时的测试。请从[安装说明](../INSTALL.md)或[开发指南](../DEVELOPMENT.md)开始，勿照搬旧版写盘或恢复命令。

核查日期为 2026-12-15。材料分成三类，Ubuntu 根系统来源、原机恢复来源、原厂驱动源码。三者不能互相替代。

## 1. Ubuntu 24.04 LTS ARM64

**官方 + 主机核验**　查看 [Ubuntu 24.04 发布目录](https://cdimage.ubuntu.com/ubuntu/releases/24.04/release/) 和 [Ubuntu Base 目录](https://cdimage.ubuntu.com/ubuntu-base/releases/24.04/release/)。本次选取 24.04.5，版本与 SHA-256 见 [inputs.json](../evidence/inputs.json)。

| 文件 | 已完成的检查 | 用途和限制 |
|---|---|---|
| `ubuntu-24.04.5-desktop-arm64.iso` | 核验签名清单中的文件名和哈希，未下载 ISO | 提供通用 ARM64 桌面安装参考，未证实该内核能访问 L420D UFS 或显示 |
| `ubuntu-24.04.5-live-server-arm64.iso` | 同上 | 可研究通用安装环境，不作为本机恢复盘 |
| `ubuntu-base-24.04.5-base-arm64.tar.gz` | 已下载到 Windows，29,936,675 B，验签、核对 SHA-256 并在内存读取 dpkg 状态 | 适合后续构造最小根。含 arm64 libc6 2.39-0ubuntu8.8、apt 2.8.3、libsystemd0，缺 systemd、systemd-sysv、udev、openssh-server |

**核验链**　按照 [Canonical 下载校验说明](https://ubuntu.com/tutorials/how-to-verify-ubuntu) 核对 CD Image 2012 密钥完整指纹 `843938DF228D22F7B3742BC0D94AA3F0EFE21092`，两份 `SHA256SUMS.gpg` 都经 gpgv 验证。Ubuntu Base 实际 SHA-256 为 `a91d5a93010193712d346d761372b7c9db6dfcf093893161c64ca107f05914f2`。ISO 只验证了清单签名，不声称验证了 ISO 文件本身。

从已验真的 Base 读取归档密钥环，验证 [noble InRelease](https://ports.ubuntu.com/ubuntu-ports/dists/noble/InRelease) 和 [noble-updates InRelease](https://ports.ubuntu.com/ubuntu-ports/dists/noble-updates/InRelease)，再按签名中的大小和 SHA-256 核对各自 `main/binary-arm64/Packages.xz`。以包记录核验 [Wayland ARM64 包](https://ports.ubuntu.com/ubuntu-ports/pool/main/w/wayland/libwayland-client0_1.22.0-2.1build1_arm64.deb) 后只解析 ELF，不执行代码。离线重复检查用 `python scripts/verify_inputs.py`。缓存只保存在当前 Host，索引会更新，后续构建应重新验证并纳入安全更新源。

| 组件 | Noble 发行基线 | 本次 noble-updates 索引 | 影响 |
|---|---|---|---|
| libc6 / systemd | 2.39 / 255.4 | 2.39-0ubuntu8.13 / 255.4-1ubuntu8.19 | 先验证 PID 1、udev 和子进程 |
| NetworkManager / wpa | 1.46.0 / 2.10 | 1.46.0-1ubuntu2.9 / 2:2.10-21ubuntu0.4 | 与 UOS 的网络栈有差异。官方 [wpasupplicant 依赖表](https://packages.ubuntu.com/noble/arm64/wpasupplicant) 使用 libssl3t64 |
| GNOME Shell / Mutter | 46.0 / 46.0 | 46.0-0ubuntu6~24.04.18 / 46.2-1ubuntu0.24.04.18 | 不能套用 treeland 内部接口 |
| libwayland-client0 | 1.22.0-2.1build1 | 该更新索引无单独条目 | 见[图形接口核查](02-comparison.md) |

**主机核验 + 推断**　[systemd v255 上游要求](https://github.com/systemd/systemd/blob/v255/README#L29-L69) 列出最低 3.15、建议不低于 4.15。厂商 5.4.96 满足版本数字，实机配置中的 DEVTMPFS、CGROUPS、INOTIFY_USER、SIGNALFD、TIMERFD、EPOLL、UNIX、SYSFS、PROC_FS、FHANDLE 共 10 项都为 y，旧 sysfs 布局关闭，uevent helper 路径为空。该对照不能证明 Ubuntu 打包版本可成功启动。PSI 关闭会影响依赖压力信息的 systemd-oomd，缺少 pids 控制器会影响进程数限制。厂商 LSM 和安全策略需独立核验。

## 2. UOS、原厂恢复与授权

**官方**　[华为针对擎云的镜像获取说明](https://consumer.huawei.com/cn/support/content/zh-cn15987006/) 明确将 L420 与 L540 列在海思麒麟 **9006C** 一类。入口为 [统信专业版资源中心](https://www.chinauos.com/resource/download-professional)，选择匹配硬件的专用版本。型号后缀、固件、授权与 OEM 定制需由供应方确认。未登录门户，未获取适配本机的 UOS ISO 或校验值，未下载非官方网盘镜像。

[统信 L420 项目镜像说明](https://faq.uniontech.com/desktop/huawei/4f94) 记录过 KLV、1050u4、20230831 的定制镜像，对应特定交付条件，文中列出固件 2.2.102.18 及以上、BIOS 1.00.56 及以上。**实机** BIOS 1.00.71，`hw-version` 包 5.7.0.38。包版本不能直接当作固件号，该项目文档也不能证明本机应刷写其中的固件。未进行任何固件操作。

**实机**　`/recovery` 对应独立 ext4 Backup，使用约 9.07 GB。`/recovery/backup` 深度不超过 3 的可见普通文件共 8 个，合计 9,010,535,022 B。仅计数和统计大小，未读取备份内容。另有 deepin-recovery-tool 和 A/B 回滚组件。不能推断它是完整的原机备份、可以独立启动，或覆盖所有 UFS LUN。Rootb 与 Backup 也不能互相替代。

**官方 + 待验**　[华为 UOS 备份与还原说明](https://consumer.huawei.com/cn/support/content/zh-cn15502599/) 区分系统备份和外部全盘备份，介绍了控制中心与 F10/GRUB 恢复路径。[华为 U 盘安装排查](https://consumer.huawei.com/cn/support/content/zh-cn15763632/) 提及 F12 启动设备选择。这些是候选入口，尚未验证本机热键、外置盘枚举、备份可读性和恢复成功率。恢复操作可能清除数据。后续先核对本机手册和相应镜像，查看恢复环境能否识别外部备份，在备用介质上演练恢复，禁止把生产盘恢复出厂当作检查手段。

**是否需要激活**　这轮无需激活。若下一阶段走 UOS 内的管理员授权路径，已有合法授权时完成系统激活可能更方便。[华为 UOS V20 开发者模式说明](https://consumer.huawei.com/cn/support/content/zh-cn15962550/) 与 [统信开发者模式说明](https://faq.uniontech.com/desktop/287f/use/5e63) 将开发者模式与 root、sudo 关联，列有在线及离线申请流程。[华为另一份 UOS V20 指引](https://consumer.huawei.com/cn/support/content/zh-cn15968109/) 先要求激活系统再获取开发者模式。系统授权激活和开发者模式是两个状态，无法据此断言这台 OEM 机必须购买新授权，或激活后自动具备 sudo。也可由授权管理员直接提供所需材料。未申请、导出机器信息或重启。

## 3. 与本机构建匹配的公开源码

| 来源 | 已取得的证据 | 缺口 |
|---|---|---|
| 实机包数据库和 `/usr/src` | 源包 `linux-5.4.96-arm64-desktop`，版本 `5.4.96-arm64-desktop-5500.57038.3`。有 headers、配置及模块清单，版权文件指向上游 Linux | 无匹配完整源码的证据，头文件和上游代码不能还原厂商驱动 |
| [上游 stable v5.4.96](https://github.com/gregkh/linux/tree/v5.4.96) 与 [kernel.org 目录](https://cdn.kernel.org/pub/linux/kernel/v5.x/) | 主机确认归档可访问。Git 标签剥离后为 `d4716ee8751bf8dabf5872ba008124a0979a5f94` | 仅作基线 |
| [deepin-community/kernel](https://github.com/deepin-community/kernel/tree/v5.4.96) | 主机检查 9,576 条 heads/tags 输出行，按 9006、KLVV、kirin、5.4.96、5500.57038 筛选，仅命中 v5.4.96 标签及其解引用，提交与上游一致。缓存 `references/deepin-kernel-refs.txt` | 仅覆盖引用名和可检索的公开资料，未穷尽所有分支内容和未公开的 OEM 源 |
| [华为开源发布中心](https://consumer.huawei.com/en/opensource/) | 提供已发布源码查询和对应源码申请渠道 | 本次未找到可验证匹配 KLVV-W5821D、此构建号及厂商驱动的完整公开包 |

**建议索取清单**　向设备供应方和统信分别索取对应源包、打包补丁和配置、编译器版本与构建规则、DT 源与固件传递说明、模块版本信息、相应可公开驱动及固件清单。提供 KLVV-W5821D、SP1KVVM L1018、Kirin 9006C、UOS 1050 OsBuild 11014.111、精确内核包版本及 2023-10-31 构建日期即可开始核对。无需在公开工单提供序列号或分区 UUID。未对外提交请求。

**验收标准**　至少比对 UTS_RELEASE、CONFIG、HUFS/Pisces、hisi-drm、Valhall r23p0、Hi1105、LSM 和 DT 匹配关系，做独立构建与模块 ABI 核对。即使源码能复现构建，固件接受签名仍是独立条件。二进制复用和再分发权限需按具体组件另查。
