# UOS 与 Ubuntu 22.04 Independent 共享文件

> 历史研发记录。旧编号、设备状态和操作授权仅适用于当时的测试。请从[安装说明](../INSTALL.md)或[开发指南](../DEVELOPMENT.md)开始，勿照搬旧版写盘或恢复命令。

## UOS Home 和 Shared

Ubuntu 文件管理器的主目录有两个入口。`UOS Home` 直接读写原厂用户的个人目录，包含隐藏文件。修改或删除会影响下次进入原厂系统看到的内容。`Shared` 适合存放共用文件。它和 `UOS Home/Shared` 指向同一个目录，修改和删除也只发生在这一份文件上。无需在两者之间复制。

| 在 Ubuntu 终端执行 | 效果 |
|---|---|
| `kuos status` | 查看当前状态和是否开机自动打开 |
| `kuos off` | 关闭 UOS Home 并停用它的开机挂载，保留主目录的 Shared |
| `kuos on` | 打开 UOS Home 并启用开机挂载 |

开关可能提示输入 Ubuntu 登录密码。关闭时先退出正在使用原厂个人目录的程序或终端。若目录忙，程序会拒绝卸载，关闭占用后重试。关闭后快捷方式保留，普通用户无法进入目标目录。此开关控制日常访问，管理员仍能挂载设备。

## 在 UOS 中重新挂载 Ubuntu

**仅在原厂 UOS 中操作。** 挂载就是把分区接入当前系统，让文件管理器能打开它。卸载会断开这个入口，保留盘上的文件。Ubuntu 运行时，第八分区就是正在使用的系统盘，不要在 Ubuntu 里卸载它。

1. 在 UOS 打开「文件管理器 → 计算机」，找到 **48 GiB** 的 Ubuntu 卷。按十进制显示时约为 **51.5 GB**。不要选 368.87 GiB 的 Data。
2. 如果能看到该卷，双击打开。若提示身份验证，在本机输入 UOS 登录密码。进入卷内的 `home → ubuntu` 即可访问 Ubuntu 个人文件。
3. 要断开时，先关闭正在使用这个卷的文件和终端，再点该卷旁边的卸载图标。主目录里的 Shared 仍可用。

若图形入口找不到，可在 UOS 终端先查看分区和挂载位置。

```sh
lsblk -o NAME,SIZE,FSTYPE,MOUNTPOINT /dev/sdd
```

这台 L420D 的[当前分区表](46-migration.md#边界)中，`sdd8` 为 48 GiB、`ext4`。如果最后一列已有路径，直接打开该路径即可。设备名、容量或类型不符时，请先重新确认分区，不要执行以下命令。每次只选需要的一项。

| 操作 | UOS 终端命令 |
|---|---|
| 挂载 Ubuntu 卷，成功后终端会显示位置 | `udisksctl mount -b /dev/sdd8` |
| 查看它当前挂在哪里 | `findmnt -nro TARGET -S /dev/sdd8` |
| 正常卸载 Ubuntu 卷 | `udisksctl unmount -b /dev/sdd8` |

如果提示正在使用，关掉占用程序后再试。遇到只读、文件系统错误或格式化提示就停止，不强制卸载、格式化或修复。另一套系统有休眠状态时不要切换系统写盘。

**验证范围**　已在 UOS 实测第八卷挂在 `/media` 下时可以双向复制和改写个人文件。以上手动卸载、重新挂载步骤作为操作备忘，尚未在这台机器上完整走一遍。下次启动是否自动挂载也待确认。未更改 UOS 的挂载设置。参见 [UDisks 命令手册](https://storaged.org/udisks/docs/udisksctl.1.html)和[统信文件管理器帮助](https://home.uniontech.com/help/zh_CN/Children/1042/dde-file-manager.html)。

## Ubuntu 端实机验证与维护

2026-12-19 UTC。分别在 UOS 和 Ubuntu 下，以普通用户从本系统个人目录复制 1 MiB 随机文件到另一系统个人目录，改写中间 4 KiB，同步、关闭、重新打开、复制回来。两轮都核对了原文和改写后全文，六个临时文件均清理。实机已验证占用时拒绝关闭、空闲时关闭及重新打开、Shared 独立可用。启用关系已核实，下次自然重启时再复核登录前自动挂载。见[验收摘要](../evidence/independent-home.json)。

[可选服务](../trial/independent/storage/kirin-uos-home.service)在原 Shared 服务之后启动、之前关闭。[开关](../trial/independent/uos_home.py)复用原设备、交换区和休眠保护，按核实过的目录编号定位原厂用户，仅额外映射该目录到 `/mnt/UOS-Home`。Ubuntu 主目录新增同名快捷方式 `UOS Home`。为兼容原厂目录中已有的绝对链接，Ubuntu 的 `/data/Shared` 只指向 `/mnt/Shared`。普通用户看不到 Data 的其他子目录。两个映射均保留禁止直接执行、使用设备节点和借程序提权的挂载选项。

[一次性部署](../scripts/independent_home.py)依据迁移后布局、当前 Shared 配置和 Windows 加密保存的原厂个人目录及父目录编号。已安装的机器不要再次安装。关闭附加功能使用 `kuos off` 即可。停止原 Shared 服务维护前，先关闭两个目录里的文件和终端。原 Shared 程序的内部检查只接受单个映射，在 UOS Home 打开时请用 `kuos status` 查看状态。关闭前先保存工作，禁止强制卸载。

## 原共享目录部署历史

**[八分区迁移](46-migration.md)后** Data 扩至 368.87 GiB。实机启动 Independent 后共享服务自动打开，普通用户可用 305.40 GiB。主目录中的 Shared 和五个子目录均可访问，1 MiB 临时文件读写比对、清理通过。下文记录首次部署时的容量和步骤，迁移后无需重装共享服务。

**跨系统验收通过。** Ubuntu 普通用户经主目录的 Shared 写入 1 MiB 随机文件并同步。用户手动重启进入默认 UOS 后，从原厂普通账户的同名入口读回，目录编号、文件编号和 SHA-256 摘要均匹配。UOS 再写入 1 MiB 并从实际路径读回成功，两个测试文件均已删除。UOS 测得 Data 可用 305.38 GiB。另在 UOS 发现 Ubuntu 系统卷在 `/media` 下可写，原厂用户有 Ubuntu 个人目录的写入权限。日常互传文件请使用主目录的 Shared。见[迁移后实测](../evidence/migration.json)。

**首次部署记录。** 完成独立版备份并返回 Independent，重新核对 kssh 指纹。仅创建两个 Shared 入口和共享目录，配置并启用 Ubuntu 服务。已实测两个 1 MiB 文件的普通用户读写和关闭后读回，均已核对清理。服务停止后第五卷只读且未挂载。用真实 Data 在隔离的只读环境按原厂路径挂入主目录，切换到普通用户编号 1000 后从 UOS 的 Shared 入口读到相同的文件编号和内容。重新开启后，Ubuntu 文件管理器已显示 Shared。见[首次部署摘要](../evidence/independent-storage.json)。

## 使用范围

UOS 本次还可通过文件管理器中已挂载的 Ubuntu 卷，进入其 `home/ubuntu` 目录复制、编辑普通文件。已实测复制进去、修改再复制回 Shared。两个账户的数字用户编号相同，UOS 对 Ubuntu 个人目录有写权限。删除或修改这里的文件会直接影响 Ubuntu，下次开机是否仍会挂载尚未确认。日常共用文件放在 Shared，避免改动 Ubuntu 的隐藏配置和系统文件。

共享目录位于原厂 Data 第五分区的 `/data/Shared`。它与 UOS 的原文件共用剩余容量。两个系统各自的主目录、程序配置、浏览器和登录信息仍各自保存。UOS 的升级备用区、恢复区和旧 Ubuntu 24.04 的两个镜像都保留。无需改分区表或启动文件。

| 系统 | 文件管理器的入口 | 实际位置 |
|---|---|---|
| 原厂 UOS | 主目录里的 Shared | `/data/Shared` |
| Ubuntu 22.04 Independent | 主目录里的 Shared 或 UOS Home 里的 Shared | `/mnt/Shared` |
| Ubuntu 22.04 Independent | 主目录里的 UOS Home | `/mnt/UOS-Home`，原厂个人目录 |

初次创建 Documents、Projects、Downloads、Pictures 和 Videos。没有自动迁移旧文件。只把希望两个系统都能查看和修改的文件放进来。在一个系统删除文件会影响另一个系统。重要资料还要另行备份。第八分区的独立版备份不含这些共享文件。

共享卷禁止直接运行程序、使用设备节点和借程序提升权限。可以编辑代码和文档，运行需要执行权限的项目时，把工具链和构建输出留在各自系统盘。两个系统应正常退出再切换，不要从休眠状态切换。若 Shared 打不开，请保留现场，不要点格式化、强行写入或向缺失的路径另建同名目录。

## Ubuntu 端的保护与停用

[控制程序](../trial/independent/shared.py)检查当前独立版、启动参数、八分区边界、整张分区表摘要、系统卷身份、交换区、休眠标志、Data 身份、错误记录和目录身份。先在管理员专用目录以只读、禁止回放日志的方式检查 Data。只对第五分区临时解除写保护，将 Shared 单独映射给用户，随后卸载外层目录。其他六个原厂分区继续只读。第五分区在共享期间可写，管理员仍能访问设备。

[服务](../trial/independent/storage/kirin-shared.service)只用于 Independent。正常关机时同步文件并卸载。若目录忙，保留现状，不强制卸载。部分旧维护工具要求七个原厂分区均只读。先保存工作，关闭共享目录中的文件和终端，临时停止共享，维护完成后再打开。

```sh
sudo systemctl stop kirin-shared.service
cat /sys/class/block/sdd5/ro
```

上面应输出 1。需要重新打开时执行 `sudo systemctl start kirin-shared.service`，用 `findmnt -M /mnt/Shared` 确认来源和权限。只想停用自动打开时用 `sudo systemctl disable --now kirin-shared.service`。保留 Data 中的目录和内容。恢复自动打开用 `sudo systemctl enable --now kirin-shared.service`。如挂载失败，先看 `systemctl status kirin-shared.service`，不要重复安装。若因目录被占用而停止失败，关闭占用者后先检查挂载状态，必要时使用 `sudo python3 -ISB /usr/local/lib/kirin/shared.py close` 正常卸载。

## 迁移前首次部署和验收

以下是初次创建 Shared 时的记录，旧命令依赖迁移前的分区布局。当前机器已经部署完成，不要再次执行。

先在 Maintenance RAM 完成[独立版备份](40-independent-backup-plan.md)并在 Windows 重新解密核验。下次在 Independent 核对新的 kssh 指纹。安装只适用于已登记的这台机器。Windows 参数 `$archive` 是刚复核的私有备份目录名，`$pin` 是本次核实的公开指纹。

```powershell
python -m scripts.gnome_client shared-check --fingerprint $pin --backup $archive
python -m scripts.gnome_client shared-install --fingerprint $pin --backup $archive
```

检查阶段只临时使用内存目录和只读 Data。安装阶段核对接电和路径冲突，只新建文件夹、入口、配置与服务。遇到同名文件、身份变化或备份不完整时停止。启用后核对普通用户读写、停止后第五卷恢复只读、重新打开读回、UOS 侧可见性。一次安装失败后可能保留新文件，请先盘点。

隔离演练用 `python -m lab.independent_shared`，只接入 408 MiB 临时模拟盘和已核验的只读工具源。演练验证错误身份和目录冲突拒绝、用户读写、占用时拒绝卸载、关闭后只读、重新打开和非 Data 范围字节不变。模拟内核没有休眠接口，模拟端提供未启用状态。实机仍要求读取实际状态。
