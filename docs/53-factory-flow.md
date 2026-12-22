# L420D 从原厂 UOS 加装 Ubuntu 22.04 Independent

> 历史研发记录。旧编号、设备状态和操作授权仅适用于当时的测试。请从[安装说明](../INSTALL.md)或[开发指南](../DEVELOPMENT.md)开始，勿照搬旧版写盘或恢复命令。

**工程验证版，支持通过兼容性检查的七分区机器。** Windows 负责组装、校验和备份，L420 从自身 UOS 开始，无需先装 Daily 或 24.04。没有自动重启。现有开发机已是八分区，只适用下面的 `drivers` 检查，不要重做分区。完整安装尚未在原厂新机实测，不能当作面向公众的安装教程。

## 目前能得到什么

- 新建 48 GiB 独立 ext4 系统盘，包含 22.04 ARM64 的 GNOME、GDM 图形登录和一个新的 ubuntu 用户。安装程序在内存中创建临时维护账户，正式密码在进入独立系统时另设。两个阶段都不继承原机账户、网络、SSH 主机私钥或 Codex 凭据。
- 一次装入[七个适配包](52-kirin-packages.md)。包括原厂设备文件、桌面、Kirin Wi-Fi 和右上角菜单、声卡与功放、蓝牙、移动存储、校时。禁用有问题的通用无线程序与网络等待服务，沿用软件绘图。保留原厂 UOS 默认启动和原有恢复选项。新增 Install RAM 和 Independent 两项。
- 临时维护系统使用安装时的同一局域网。Windows 地址由 UOS 上的 SSH 连接取得，需在这个网段内且安装期间不变。新装桌面默认通过 DHCP 取得网关与 DNS，允许切换常用私有网段。命令行在 inspect、stage 或 setup 加 --lan-only 可选内网模式。时区、浏览器、共享目录和 Codex 需另外配置。校时服务要有网络才可校正。桌面 GPU 加速、指纹和深度睡眠尚未验收。
- 安装后在本机运行 `kssh` 才开放临时管理，关闭窗口停止监听。后续可用同一控制器的 `kirin-plan` 和 `kirin-upgrade` 加 `--machine`、`--fingerprint`、`--packages desktop` 预览或升级。默认选择除设备固件外的适配组件。会验证配对、安装完成记录和 Ubuntu 卷，实际版本及文件检查复用已有更新器。开发机的手工安装版仍需另做迁移。

## 从哪里开始

普通用户请先看[Windows 离线安装包和图形向导](54-portable-installer.md)。以下是开发用命令行流程，使用 Windows 上的 Python 3.14、Git for Windows、OpenSSH、pywin32、cryptography 和 zstandard。先通过可信方式核对 UOS 的 SSH 主机身份，确保 Git 的 SSH 已记录该主机。UOS 必须能使用 sudo。密码只在控制器隐藏提示或 L420 本机输入，不能填在命令参数里。

完整流程需要两份已核验的本地镜像。用 `--image` 指向[桌面构建](51-factory-install.md)得到的 `jammy.squashfs`，用 `--bootstrap` 指向通用内存启动包 `kirin-ubuntu-ram.gz`，后者默认为 `references/p3/candidate/` 下的同名文件。内存启动包仅运行启动工具，最终桌面只安装 Jammy。两份输入合计约 1.4 GiB。另需 `references/offline-net/` 中与[离线清单](../evidence/offline-net.json)匹配的包，启动层取用四份动态库和无线地区规则，不装通用无线客户端。空缓存下载和构建仍待串联。禁止公开私有缓存。

**第一轮只做只读验收。** 下面命令中的大写参数由操作者换成本机值。若只核查原厂文件，包括在现有机器上进 UOS 检查，用第一行即可。它只返回不匹配的组件名，不返回文件或设备标识。第二行要求兼容的七分区，读取原机材料并试构建，不写目标盘。

```powershell
python -B -m scripts.factory_install drivers UOS_IP --user UOS_USER
python -B -m scripts.factory_install inspect UOS_IP --user UOS_USER --image JAMMY_IMAGE
```

## 可选的原厂补充包

在 Windows 上运行 `inspect`、`stage` 或 `setup` 时，安装器会自动查找 `references/jammy/factory22/kirin-l420d-uos1050-v1.zip`。保留 ZIP 原文件即可，无需解压。此包只提供 30 个原厂组件，Ubuntu 镜像和七个适配包的构建流程照常使用。

| 选择 | 安装器行为 |
| --- | --- |
| 不放补充包 | 自动从目标 UOS 读取并校验 30 个文件 |
| 默认目录放入正确的包，或用 `--supplement 路径` 指定 | 在 Windows 校验整包和每个文件，准备和写入阶段都跳过 UOS 驱动提取 |
| 使用 `--from-uos` | 主动忽略默认缓存，改用目标 UOS |
| 指定文件不存在，或发现的包损坏、版本不对 | 在登录 UOS 前停止，不自动混用或覆盖 |

无论驱动来自哪里，都要通过目标 UOS 核对主板、内核、七个分区和启动文件，并为目标机单独生成启动配置。已有八分区的机器仍被拦截。

在匹配的 UOS 上导出个人离线副本，可以在 Windows 执行以下命令。它始终读目标 UOS，只在 Windows 保存上述 ZIP。已有文件只做一致性核对。

```powershell
python -B -m scripts.factory_install drivers UOS_IP --user UOS_USER --save-pack
```

**实机核对**　开发机 UOS 的 30 项原件全部匹配。ZIP 为 10,295,212 字节，SHA-256 为 `3a13fa9b7d13cf9191cc6770fdfd30a66b0e8252e66c2a0d1e659db4a9527447`。仅按固定清单读取无线、蓝牙和声音相关软件、固件与配置，不包含用户网络、口令、SSH 密钥、启动菜单或分区表。它是未加密的厂商文件私有副本，不随代码发布。未来提供公开下载前需核实再分发许可。

原厂麦克风、扬声器、六声道和功放的四份配置各比现用 Ubuntu 版本多一个末尾换行。ZIP 保留原始字节。两条路径均先检查原件摘要，仅在构建时去掉这四个换行，随后再次检查成品摘要。用相同模拟分区表、卷身份及配对参数，分别按 UOS 回传格式和 ZIP 格式输入这组实机原件，七个适配包与既有版本相同，三个启动附件和附加菜单逐字节一致。尚未在全新机器上执行写盘。

## 新机分阶段验收

**分阶段进行首次实机测试。** 首次实机试验应在独立备份、抢救路径、原厂入口均已核验后开始。只读初筛不证明可以缩容。Windows 按[实际用量与压缩结果](54-portable-installer.md#备份需要多少空间)准备。L420 自身的 Data 需空闲超过 68 GiB，Boot 超过 300 MiB。只支持已核对的硬件、固件、分区边界、UOS 发行与内核、菜单模板和原厂软件摘要。

1. `stage` 使用与 `inspect` 相同参数。备份原分区表和启动文件到 Windows 并加密读回。输入 `STAGE` 后才在 Data 新建私有安装目录，并在 Boot 新增三个附件。最后才发布检查过语法的附加菜单。既有文件一律不覆盖。记录 Windows 输出的本机档案名。
2. 保存工作并确认在场、接电，人工重启选 **Ubuntu 22.04 Install RAM**。在内屏设置本次临时密码，登录后用 Kirin Wi-Fi 连接回同一网络，终端输入 `kmaint` 并保持窗口打开。核对临时主机的完整公开指纹。
3. 在 Windows 运行 `python -B -m scripts.factory_install preview RAM_IP --machine MACHINE --fingerprint FINGERPRINT`。检查七个分区只读、交换区和休眠未使用、供电及电池余量、文件系统健康、分区表与介质。只在内存中试装七包和用户环境。首次实机在这一步停止，先验证返回 UOS。重新进入 RAM 会更换身份。
4. 正式测试使用 `install` 和当次 RAM 信息，先重做预检。将离线 Data 已分配内容、Boot 和 EFI 压缩发送至 Windows，分块加密，逐块读回并完整解压核对。输入 `INSTALL` 后才缩小 Data。复查通过再追加第八分区，校验其他分区项，创建新文件系统，复制桌面，安装七包。卸载并只读复查后写入与新卷绑定的完成标记。未通过时 Independent 拒绝进入桌面。
5. 再次确认在场、已保存、接电后，人工重启选 **Ubuntu 22.04 Independent**。按提示设置正式密码，使用 ubuntu 登录。手动验收图形界面、无线菜单和重连、声音、蓝牙、移动盘、外屏、软件与个人文件跨重启保留、关机和原厂 UOS。首次设密在英文键盘环境下完成。

待分阶段验收通过，常规流程用 `setup` 代替以上各阶段的 Windows 命令，参数与 `inspect` 相同。控制器会等用户选启动项、输入维护地址、核对 SSH 身份及确认写入。没有无人值守切换启动项。

## 中断处理与证据

断线时保持电源，不要重发安装命令或强制重启。Windows 的 `references/jammy/factory22/` 保存逐机加密的原表、原启动文件、安装记录和离线备份，仅限原 Windows 用户读取。发送安装请求前写一次性标记，后续拒绝重放。若 SSH 中断，先由维护环境核对 `/run/kirin-factory-work/install.log`、两份分区表、Data 超级块和完成标记。内存日志重启后消失。正常八分区仍可走同一只读维护入口，前提是 Data 尚能干净挂载且其中安装源完好。若分区表损坏或介质不可读，不能保证这个入口仍可用。没有自动还原或清理功能。

[模拟程序](../lab/factory_flow.py)仅允许项目内的全新稀疏文件，逻辑容量约 476 GiB，按实际写入分配。测试成功或异常退出时删除本轮临时目录。使用 ARM64 QEMU，无网卡，合成七分区和测试文件。运行 `python -B -m lab.factory_flow JAMMY_IMAGE PACKAGE_DIRECTORY`。加 `--small` 可改用约 256 GB 的合成盘，加 `--lan-only` 可验收内网配置。软件包路径需在私有 `references/jammy/kirin-packages/` 下。模拟共用[分区和复制流程](../trial/factory_storage.py)、[首装配置](../trial/independent/factory_profile.py)及[正式启动代码生成器](../trial/factory_boot.py)，替换硬件专属保护、无线与密码输入，停在启动桌面之前。[测试记录](../evidence/factory-flow.json)区分真实执行和待验范围。
