# 02 · L540 对照和移植取舍

> 历史研发记录。旧编号、设备状态和操作授权仅适用于当时的测试。请从[安装说明](../INSTALL.md)或[开发指南](../DEVELOPMENT.md)开始，勿照搬旧版写盘或恢复命令。

## 固定审查版本

Windows 的 `references/` 已保存下列三个独立 Git 仓库和一份网页原文。源码只读审查，未运行安装脚本、二进制或 CI。链接固定在本次检查的 commit，完整 SHA 和网页哈希见 [inputs.json](../evidence/inputs.json)。

| 社区材料 | 版本与范围 |
|---|---|
| [kegechen/kirin9006c-deepin25](https://github.com/kegechen/kirin9006c-deepin25/tree/13c095ae029579667886589b15b499b1f16a857e) | main · `13c095ae029579667886589b15b499b1f16a857e` · 2026-11-30。README、安装脚本、引导、服务、GPU 和网络适配 |
| [同作者排障记录](https://kegechen.github.io/2026/11/25/kylin-9006c-deepin25-arm-pitfalls/) | 2026-11-25 发布，页面元数据最后修改 06:00 UTC。缓存 `kylin-9006c-deepin25-arm-pitfalls.html`。它与第一个仓库属于同一实践，不能算两次独立验证 |
| [liuwang97/l410-mainline](https://github.com/liuwang97/l410-mainline/tree/6d43b38010363dac457ee4fb7eb5824fd4684a61) | main · `6d43b38010363dac457ee4fb7eb5824fd4684a61` · 2026-10-08。Debian 环境、GRUB、硬件文档、测试组织 |
| [liuwang97/linux-l410](https://github.com/liuwang97/linux-l410/tree/a7b37088ae4c02ccd242f8af986905e48cae6e0a) | l410-6.18 · `a7b37088ae4c02ccd242f8af986905e48cae6e0a` · 2026-10-08。以 v6.18.54 为基础，浅克隆一个提交，稀疏检出 l410、UFS、Kirin 990 显示和时钟相关目录。当前提交其他文件可用 `git show HEAD:路径` 查阅 |

## 逐项对照

“L540”列均为作者自述或源码示例，缺少原始证据处明确留空。“L420D”列取自[实机记录](01-target.md)。最后一列为工程判断，尚未在 Noble 上实测。

| 项目 | L540-001 / deepin 25.3 | L420D / 原厂 UOS | 对 Ubuntu 24.04 的意义 |
|---|---|---|---|
| 主板、SoC、DT | Kirin 9006C，hisilicon,baltimore。示例 boardid=0x2456 | KLVV-W5821D，SP1KVVM L1018，同 SoC、DT 根和 boardid | 可以参考板级路径，缺少双方完整 DT 及固件哈希，不能判定板卡完全相同 |
| CPU、内存 | ARM64，示例 maxcpus=8，RAM 未核实 | ARM64 8 核，约 15.46 GiB 可见 | 不据此推定相同内存布局和保留区 |
| 固件信任链 | 沿用原机 GRUB，可一次选择目标。未给出本次可核实的 Secure Boot 读数 | Byosoft 1.00.71，Secure Boot 开，Boot0003 指向 grubaa64.efi | 先核对本机菜单、签名和文件，保留当前信任链 |
| 存储 | UFS、独立 Boot、Roota/Rootb、Data，目标已用 Rootb | HUFS/Pisces，四 LUN，Rootb 25 GiB 有 ext4，Backup 独立，Data 有多处绑定 | 不直接复用分区名、GRUB 磁盘序号、用户目录或备份策略 |
| 内核和 initrd | `5.4.96-arm64-desktop`，沿用原厂二者，完整构建号未核实 | 同 release，`5500.57038.3`，已核对[本机开机文件](07-boot.md) | 版本名相同不足以混用，对照本机文件指纹 |
| 早期执行 | 作者在 systemd 255 启动子进程时见 access_verify 等待，使用 d25-init | elfverify 已注册，守护程序活跃，社区所依赖的状态路径当前不存在，UOS systemd 241 | 检查授权策略与执行进度，缺少状态路径不代表验证已关闭 |
| init 选择 | 作者记录 UOS 可忽略 init 参数 | 本机实际 initrd 已确认有 `uos_config_init` 条件分支 | 新根预期提供标准 `/sbin/init`，需验证目标根未挂载原厂 Boot 时的行为 |
| 调度 | RT_GROUP_SCHED 与 treeland 实时调度冲突 | RT_GROUP_SCHED=y，CGROUP_PIDS=n，PSI=n | 先检验 systemd、cgroup、实时线程，不移植 treeland 服务覆盖 |
| 显示 | hisi-drm，2160×1440，renderD128 用于显示控制器 | eDP 同分辨率，card0 和 renderD128 均属 hisi-drm | 分开测试 KMS 显示、渲染和 DMA-BUF 传递 |
| GPU | Mali-G78 22 核，Valhall r23p0，libmali.so.0.23.0 | gpuinfo 一致，内建 r23p0，用户库同名，未获对方哈希 | 这是复用价值最高的用户库候选，先解决 Wayland ABI |
| 桌面 | ddm 0.4、treeland 0.11、私有 wlroots 0.20.2 | LightDM、KWin Wayland、Xwayland | Ubuntu GNOME 46 / Mutter 或轻量会话均须单独适配 |
| Wi-Fi | 文档称 Hi1103，未见等价 PCI 原始清单。p2p0、station dump 有问题 | PCI 19e5:1105、plat_1105、DT、固件均指向 Hi1105。存在 p2p0、名为 1103 的启动脚本 | 不假定硬件完全相同，也不凭脚本名推翻 PCI 证据。缺陷必须重测 |
| 网络用户态 | NM 1.44，替换为 UOS 定制 wpa 2.9，使用 OpenSSL 1.1 | NM 1.14、wpa 2.9 +hisi、OpenSSL 1.1 | Noble NM 1.46、wpa 2.10、OpenSSL 3。先用有线管理，另测无线 |
| 蓝牙 | UOS hciattach-hisi | BlueZ 5.50 变体经 `/dev/hwbt hisi` 工作，hci0 存在 | 适合独立保留 attach 程序，分开验证 BlueZ、固件、服务顺序 |
| 有线 | 未给出可核对的 PCI ID | RTL8168，r8168 内建，链路 down | 先测实体有线链路，作为 SSH 管理候选 |
| 音频 | DA Combine 相关 PipeWire / WirePlumber 规则 | DA Combine v5、HDMI、hw-audio | 比对 ALSA 名称、UCM 和策略格式，保守音量验证 |
| 视频、输入与电源 | 作者报告 Xwayland 软件渲染、视频软解，另含生物识别和会话补丁 | 触控板、键盘、camera、fingerprint 已枚举，未验证解码、续航、挂起 | 不把社区帧率、功耗和登录扩展作为本机能力 |

## 代码复用决策

下列相对路径以 [L540 固定版本](https://github.com/kegechen/kirin9006c-deepin25/tree/13c095ae029579667886589b15b499b1f16a857e) 为根。

| 源码位置 | 社区实现与风险 | Ubuntu 处理建议 |
|---|---|---|
| [安装器](https://github.com/kegechen/kirin9006c-deepin25/blob/13c095ae029579667886589b15b499b1f16a857e/install-deepin25.sh#L332-L375) 332–375、443、470–498、836–860 | 含 USB 初检、菜单模板检查、格式化、复制 /vendor 和安全存储、写 custom.cfg、设置下次启动。作者标注 USB 路径属实验性 | 复用身份核对、分步检查的思想。重新设计 Ubuntu 根构建、授权和启动流程。不执行原安装器，不迁移账号哈希、私密数据、日志或整套安全存储 |
| `examples/grub-custom.cfg`、`hisi-next-boot`、`trial-boot/` | 复用内核与 initrd，运行后自动续写 next_entry。守护脚本依赖桌面或网络状态 | 主机离线检查原菜单和回退逻辑，首次只考虑人工单次选择。不上自动续写、基于 ping 的重启或 swap 日志 |
| [d25-init](https://github.com/kegechen/kirin9006c-deepin25/blob/13c095ae029579667886589b15b499b1f16a857e/rootfs/usr/local/sbin/d25-init) | 涉及改变系统验证状态、写块设备、强制重启，依赖厂商实现 | 只借用故障定位思路。先查厂商支持的开发或签名路径。策略不允许时停止，不能把改安全状态当作移植前提 |
| `scripts/fetch-uos-blobs.sh`、`hisi-patch-check` | 从原机提取依赖，按版本与校验值检查补丁 | 用 [文件指纹](../evidence/target.json) 建立最小依赖清单。逐包核对授权、SONAME、符号版本和更新来源。只读检查先于修复，不沿用全局 apt 钩子 |
| `src/mali-compat.c`、`src/hisi-mali-egl.c` | 补 Wayland 私有引用计数、GBM、EGL 和 GLES 差异，涉及内部结构布局 | 可作为接口测试用例来源。用小型独立进程验证对象寿命、格式和同步，禁止覆盖系统 Mesa 或全局预加载 |
| `src/tl-norender.c`、`src/tl-malibuf.c` | 绕开特定 render node 路径，处理缓冲区和 XCB，向 treeland 添加 mali_buffer_sharing v5 | 严格依赖特定 wlroots 内部布局，不能接入 Mutter。需选兼容的合成器或另写合成器适配，保留软件渲染对照组 |
| `src/nm-station-fix.c`、`rootfs/etc/systemd/system/` | 拦截 sendmsg 并改写站点查询，替换 wpa 和 hciattach 服务 | 保留诊断思路，优先验证原生栈及可维护补丁。只在证明同一故障后评估隔离适配，不把旧 OpenSSL 注册到全局 |
| ddm、treeland、DDE、手机解锁、SELinux 标签维护、壁纸与看门狗 | 依赖 deepin 的桌面、认证和应用生态 | 排除出最小 Ubuntu 系统，不改认证链，不批量改扩展属性 |

### 已证实的图形接口差异

**实机 + 主机核验**　目标 `libmali` 对下表三个私有符号均为 UND，UOS 客户端库提供定义。Windows 从签名索引核对 `libwayland-client0_1.22.0-2.1build1_arm64.deb`，读取 AArch64 ELF 的动态符号表，结果见 [inputs.json](../evidence/inputs.json)。检查的是可对外链接的定义，文件中偶然出现同名字符串不算导出。

| 符号 | UOS 客户端库 | Ubuntu Noble 客户端库 |
|---|---|---|
| `wl_proxy_ref` | 有 | 无 |
| `wl_proxy_unref` | 有 | 无 |
| `wl_proxy_get_refcount` | 有 | 无 |
| `wl_proxy_destroy` | 未查 | 有，用作解析对照 |

**推断**　仅复制 `libmali` 和 `libc_secshared` 无法由这份标准 Ubuntu Wayland 库满足全部导入。实际失败发生在加载还是调用、是否有其他符号提供者、合成器能否接受私有协议，仍待运行验证。

## L410 两个项目的边界

* [l410-mainline 的引导脚本](https://github.com/liuwang97/l410-mainline/blob/6d43b38010363dac457ee4fb7eb5824fd4684a61/boot/grub-entry.sh) 针对 Kylin 的 SYSBOOT 和另一套 boot.cfg。可借鉴 `docs/hardware/` 按硬件记录证据、`docs/testing/` 组织快速检查与长测。原脚本涉及写入、负载和扫描，未执行。
* [linux-l410 的 UFS 实现](https://github.com/liuwang97/linux-l410/blob/a7b37088ae4c02ccd242f8af986905e48cae6e0a/drivers/ufs/host/ufs-kirin.c#L991) 匹配 `hisilicon,kirin-ufs`，含 Kirin 990 / taurus 初始化。本机为 `hisilicon,hufs` 和 Pisces。显示修补指向 `dpe@E8400000`、`mali@FE140000`，实机分别是 `E8900000`、`FED40000`。L410 的 Mali-G76、Panfrost 路径不证明 G78 可用。
* 可复用 [配置分片、DT 修补分层和诊断 initramfs 的组织方式](https://github.com/liuwang97/linux-l410/tree/a7b37088ae4c02ccd242f8af986905e48cae6e0a/l410)。若将来推进新内核，必须从 L420D 的授权 DT、硬件资料和相应代码重新验证。不能使用 L410 内核、DTB、PHY 固件、电源时序或分区脚本。
