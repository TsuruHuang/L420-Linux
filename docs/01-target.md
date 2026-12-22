# 01 · L420D 实机调查

> 历史研发记录。旧编号、设备状态和操作授权仅适用于当时的测试。请从[安装说明](../INSTALL.md)或[开发指南](../DEVELOPMENT.md)开始，勿照搬旧版写盘或恢复命令。

**补查更新**　[内置盘调查](05-internal.md)已核实 Rootb 是升级备份。[原厂开机文件核查](07-boot.md)已确认开发者模式开启、管理员权限可用，实际启动菜单和早期开机工具包可读。下文保留初次采集时的证据范围。备份的可恢复性仍未知。

**实机**　2026-12-16 UTC。下文行号仅用于定位原始检查记录，原始日志不公开。见[脱敏核验摘要](../evidence/target.json)。SSH 和 SCP 均返回 0，远端与下载文件的 SHA-256 一致。使用普通账户检查。

**用户提供，未重测**　能进入 BIOS、UEFI、GRUB，User/Mount/PID namespace 已实测，可通过 Bubblewrap 运行 Ubuntu 24.04 和 glibc 2.39。这些结果支持用户态兼容性，尚未覆盖固件到 Ubuntu PID 1 的启动路径。

## 1. 板级身份与运行环境

| 读数 | 实机结果 | 行号 |
|---|---|---|
| 型号 | DMI 为 `HUAWEI QingYun L420 KLVV-W5821D`，板号 `SP1KVVM`、板版本 `L1018`。文中 L420D 沿用用户称呼 | 116–134 |
| 固件 | Byosoft BIOS 1.00.71，日期 2024-05-16。未确定华为完整固件版本号 | 129–134 |
| SoC 与内存 | Kirin 9006C，aarch64，8 核在线，页大小 4096 B。三组 CPU 为 4+3+1，最高 2.045/2.544/3.130 GHz。MemTotal 16,212,320 KiB，约 15.46 GiB | 25–152 |
| 发行版 | UOS Desktop 20 Pro 1050，OsBuild 11014.111，eagle。glibc 2.28，systemd 241，当前为混合 cgroup 层级 | 6–29、8575–8588、9025 |
| 内核 | `5.4.96-arm64-desktop`，构建 `#5500.57038.3 SMP PREEMPT`，GCC 8.3，2023-10-31。源包字段 `linux-5.4.96-arm64-desktop`，版本 `5.4.96-arm64-desktop-5500.57038.3` | 25、8997–8999、9788–9799 |
| 设备树 | `model=HUAWEI Kirin 9006C`，`compatible=hisilicon,baltimore`。`/proc/device-tree` 指向运行设备树。枚举 1,120 条 compatible 记录、253 条总线绑定。未见 `/sys/firmware/acpi` | 400–1779 |
| 配置与模块 | `/proc/config.gz` 可读，已采集解压内容。`modules.builtin` 737 行、`modules.dep` 96 行，`/proc/modules` 当时 7 项，含 filearmor、uos_resources、uos_bluetooth_connection_control。headers 已装，未发现完整匹配源码树 | 202–399、1780–8525 |

**解释**　设备树包含禁用节点和多个候选硬件。数量不等于可用设备数。`/sys/firmware/fdt` 文件可见，837,926 字节、仅 root 可读。此次只记录可读实时树属性和绑定，没有取得原始 DTB。不能从设备树名称猜 GPU 代际，实际 GPU 由 `gpuinfo` 确认。

## 2. UFS 和挂载

**实机**　同一 `f8300000.ufs` 主控下有四个 LUN，设备 HISI THR935GFCV100HDF，修订 0232。DT `ufs@F8200000` 的兼容串为 `hisilicon,hufs`，绑定 `ufshcd-kirin`。配置为 `SCSI_HUFS=y`、`SCSI_UFS_PISCES=y`。见 3673–3674、8529–8638 和 `BIND platform f8300000.ufs`。下表是当时的内核设备名，未来插入 USB 后顺序可能改变。

| 设备 | 容量 | 类型 / 标签 | 当前用途 |
|---|---:|---|---|
| sda、sdb | 各 4 MiB | 独立 LUN | 不作安装候选 |
| sdc | 1.25 GiB | 32 个分区 | 含 boot_ctrl、teeos、fastboot、oeminfo 等，全部保留 |
| sdd | 510,740,398,080 B | 主数据 LUN | 约 475.7 GiB |
| sdd1 | 300 MiB | vfat / EFI | `/boot/efi` |
| sdd2 | 1.5 GiB | ext4 / Boot | `/boot` |
| sdd3 | 25 GiB | ext4 / Roota | `/`，本次运行根 |
| sdd4 | 25 GiB | ext4 / Rootb | 未挂载，当前用户无块设备读取权限 |
| sdd5 | 约 388.9 GiB | ext4 / _dde_data | `/data`，其子目录又绑定到 `/home`、`/opt`、`/var`、`/root` |
| sdd6 | 19 GiB | ext4 / Backup | `/recovery` |
| sdd7 | 16 GiB | swap / SWAP | `/proc/swaps` 列出，内核参数指定为 resume 设备 |
| zram0 | 2000 MiB | zram | 交换设备，优先级 3 |

**风险判断**　Rootb 有文件系统和独立 UUID。已装 `deepin-ab-recovery 1.3.37-1` 并存在回滚模板。无法确认 Rootb 是否存有可回退系统、升级状态或其他文件，禁止按空分区处理。`/data` 承载 UOS 的包数据库和用户环境，不应沿用整套绑定。`/proc/meminfo` 的 SwapTotal 只报 2,047,996 KiB，而 `/proc/swaps` 同时列出 sdd7 与 zram0（110–114、8600 附近）。原因未确认，两个系统不能共享休眠状态。

## 3. 启动证据的层级

1. **固件记录**（8639–8726、9930–9932）　64 位 UEFI，BootCurrent 0003，BootOrder 0003,0001,0000。当前项指向 UFS LUN 3 的 GPT 第 1 分区 `\EFI\BOOT\grubaa64.efi`。`mokutil` 报 SecureBoot enabled，EFI 变量 SecureBoot=1、SetupMode=0。这个路径不证明实际 EFI 文件签名者、shim 顺序或第三方 EFI 的信任状态。
2. **运行参数**（8640）　`BOOT_IMAGE=/vmlinuz-5.4.96-arm64-desktop`，`root=UUID=…` 对应 Roota，`ro`、`boardid=0x2456`、`maxcpus=8`、`console=ttyAMA6,115200`、`dma_zone_only=true`、`swiotlb=2`、`pcie_aspm=off`。另有 `resume=/dev/sdd7`、强制休眠和强制检查修复参数。板级参数须逐项核对，不能复制整行到新根。
3. **已装文件及模板**（8655–8716、9654–9666、9775、9835–9929）　GRUB EFI ARM64 2.04.42-18，另有 `hw-grub-efi-arm64-signed`、`shim-signed`。`/etc/default/grub` 有重复的 DEFAULT=0、TIMEOUT=1。`00_header` 有 next_entry 消费逻辑，`41_custom` 引用 custom.cfg。`11_deepin_ab_recovery` 依赖备份信息。UOS initramfs-tools 0.137.46-deepin1 的 `init:418–447` 包含 `uos_config_init`，可以按目标根 fstab 临时挂载 Boot，再根据 GRUB 配置条件将 init 重置为 `/sbin/init`。
4. **不可读或待验**　`/boot` 为 root 0700，无法读取实际 grub.cfg、grubenv、ESP 二进制、内核文件和启动所用 initrd。已装模板不能证明生成物一致，更不能证明下次启动项能自动清除。未确认 GRUB 临时编辑授权、固件对外置设备的策略、pstore 持久性或串口物理可达性。内核虽有 PSTORE_RAM、PSTORE_CONSOLE 和 DT ramoops 节点，仍需独立验证。

## 4. 显示、网络、音频与依赖

| 子系统 | 实机证据 | 边界 |
|---|---|---|
| 显示 | `hisi-drm` 同时承载 card0 和 renderD128，fb0 为 hisidrmfb。eDP-1 已连接启用，2160×1440，HDMI-A-1 未连接。LightDM、kwin_wayland、Xwayland 运行中（8730–8765、8920–8946） | render 节点存在无法证明硬件 EGL。未做外屏、渲染、睡眠测试 |
| GPU | `fed40000.mali` 绑定 mali，`/dev/mali0`。gpuinfo 为 Mali-G78 22 cores r0p1 0x9202。内建 Valhall r23p0，包 `mali-valhall-r23 1.3.6`（225 附近、1701、9625、9650–9669） | GPU 硬件修订与驱动版本分开记录 |
| 有线 | PCI `10ec:8168`，r8168 内建，enp1s0 当时 down（155–157、4023、8847） | 未验证链路、DHCP 和早期可用性 |
| Wi-Fi | PCI `19e5:1105`，`hi110x_pci` → `plat_1105`，DT 和内核都指向 Hi1105。wlan0 up、p2p0 down、phy0 可见，NetworkManager 和 wpa_supplicant 活跃（160、455、1582、6828、8847–8916） | 未采集 SSID、密码，未测试扫描、吞吐、重连或 station dump |
| 蓝牙 | `hisi_bfgx`、`/dev/hwbt`、hci0，`hciattach -n /dev/hwbt hisi` 服务与 BlueZ 活跃，两种无线的 rfkill 均未阻断（8736、8880–8933） | 未配对或测试蓝牙音频 |
| 音频与输入 | DA Combine v5、hisi-hdmi，`hw-audio 4.1000.023` 提供 HiFi 镜像。I²C 触控板 06CB:CEAD、键盘 14F3:1400、指纹、摄像头节点存在（170–198、9650–9678） | 枚举无法证明 Ubuntu 上能用 |

**实机文件依赖**（8949–9042、9456–9518、9650–9758）　以下来自包归属、`readelf`、固件配置或服务定义。没有运行厂商二进制进行测试。17 个文件的 SHA-256 已存入 [摘要](../evidence/target.json)。

* `libmali.so.0.23.0` 直接需要 `libc_secshared.so`（hw-osal 1.0.5）、Wayland client/server、libdrm、X11/XCB/DRI3、xshmfence、C++ 及 C 运行库。它导入 `wl_proxy_ref`、`wl_proxy_unref`、`wl_proxy_get_refcount`，UOS 的 libwayland-client0 1.16.0.3-deepin.1.2 全部导出。还发现 `mali_buffer_sharing_interface`、`gbm_bo_get_fd` 和 EGL KHR 图像入口。
* `hw-kv-conn 2023.08.25` 提供 `/vendor/firmware/hi1105/pilot/`、`cfg_noah_nr_vb.ini` 及 `1103start.sh`。配置引用 VECTORS、RAM_VECTOR、WL_ITCM 和 PLAT_RAM_EXCEPTION 等固件。110x.service 报成功且 active/exited，但脚本含 1103 模块路径，本机没有 `/vendor/lib/modules`。脚本名不能替代 PCI、DT 和驱动绑定证据。未验证实际下载到芯片的文件集合。
* `wpasupplicant 2:2.9.22.8-1+hisi` 归属路径 `/sbin/wpa_supplicant`，依赖 OpenSSL 1.1 的 libssl 和 libcrypto、libnl-3/genl/route、libpcsclite、libdbus、libdl、libm、libc 和加载器。NetworkManager 为 1.14.6.30-1+deepin。`hciattach` 来自 BlueZ 5.50.33-1+dde，直接依赖 libpthread、libc 和加载器。直接依赖未覆盖 dlopen、服务时序、协议及配置文件。

## 5. 权限和系统限制

**实机**（9520–9599、9926–9949）　UID 1000，属于 sudo、netdev 等组，CapEff/CapPrm 为 0。采集进程 NoNewPrivs=0、Seccomp=0。`sudo -n -l` 返回 1 并要求密码，未做密码认证或特权执行。此结果既不能证明有系统级 sudo，也不能证明永远没有。`/boot`、FDT、sdd 和 sdd4 无读权限。GPU 节点对当前账号可读写，未实际打开写入。

**实机**　securityfs 已挂载，LSM 列表为 capability、elfverify、apparmor、uosmanager。`CONFIG_SECURITY_ELFVERIFY=y`，`deepin-elf-verify.service` 活跃，但 `/sys/kernel/security/elfverify/status` 返回路径不存在。只描述当前 UOS 会话。早启动的状态、策略和接口寿命未知。`dmesg_restrict=1`，未读取完整内核日志。user.max_user_namespaces 为 62709。`unprivileged_userns_clone` 这个 sysctl 路径不存在，其缺失不能判定 namespace 不可用。

**实机 + 设计影响**　SECCOMP_FILTER、USER_NS、PID_NS、MEMCG、CGROUP_BPF、RT_GROUP_SCHED 已启用。CGROUP_PIDS 和 PSI 明确未启用。需在 Noble 上另测资源限制、OOM 行为、沙箱与实时调度。UEFI Secure Boot、模块签名配置、UOS 用户态执行检查是不同层次，任何一层的读数均不能替另一层作结论。
