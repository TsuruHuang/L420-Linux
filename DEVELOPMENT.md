# 继续开发 L420 Linux

主线是华为擎云 L420D 的 Ubuntu 22.04 独立桌面。当前基线为 `v4.6.1-rc.1`。解压开发包即可编辑和测试，不要求已有的 Git 仓库、设备账户或本机历史缓存。

## 准备环境

只想验证整套工程时，可直接按[重建指南](REBUILD.md)操作。下文适合建立持续使用的开发环境。导入原料包后，可离线使用下文的安装命令，把依赖目录改为 `references/factory-win/wheelhouse`。

在 Windows x64 上安装 64 位 Python 3.12，包含 pip 和 Tk 图形组件。建议选择较短、可写的普通目录，避免符号链接。打开项目根目录的 PowerShell，使用下面的命令为项目单独建立 Python 环境。它不会改变系统默认 Python。

```powershell
py -3.12 -m venv .venv
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install --only-binary=:all: --require-hashes -r requirements-dev.txt
& $python -m pip check
& $python -m unittest discover -s tests
```

当前开发测试基线为 380 项。正常结束会显示 `OK`。测试会使用临时文件和模拟数据，部分输出会提及重启、配对或写盘，这些测试不会向真实机器发送命令。测试所需的 `references` 和 `references/p2` 空目录会自动创建。如发现测试依赖真实设备文件，请用合成输入修复测试，不要复制真实凭据。

如果需要离线使用，可先在相同的 Windows 和 Python 版本上下载全部 22 个固定依赖，再把 `wheels` 目录带到开发电脑。在新建环境后执行下面的离线安装命令。

```powershell
# 在可联网的 Windows 上准备
py -3.12 -m pip download --only-binary=:all: --require-hashes -r requirements-dev.txt --dest .\references\wheels

# 在开发电脑的项目目录中安装
.\.venv\Scripts\python.exe -m pip install --no-index --find-links .\references\wheels --only-binary=:all: --require-hashes -r requirements-dev.txt
```

## 先找到要改的地方

| 任务 | 主要文件 | 建议先跑的测试模块 |
| --- | --- | --- |
| 安装向导和本机预检 | [向导](scripts/factory_wizard.py)、[连接和检查](scripts/factory_client.py)、[只读探针](probes/factory_readiness.py) | `tests.test_factory_readiness`、`tests.test_factory_portable` |
| 安装步骤与写盘保护 | [安装控制](scripts/factory_install.py)、[启动组装](trial/factory_boot.py)、[离线安装](trial/factory_offline.py) | `tests.test_factory_flow`、`tests.test_partition_backup` |
| 驱动、网络、声音、桌面 | [七个适配包](scripts/kirin_packages.py)、[桌面端源码](trial/independent/) | `tests.test_kirin_packages`、`tests.test_wifi_panel` |
| 共享文件和 UOS 个人目录 | [共享目录](trial/independent/shared.py)、[个人目录](trial/independent/uos_home.py)、[开关](trial/independent/share_control.py) | `tests.test_independent_shared`、`tests.test_independent_home` |
| 发布内容和压缩包 | [导出规则](scripts/factory_release.py)、[打包](scripts/factory_portable.py)、[开发构建](scripts/developer_kit.py) | `tests.test_developer_kit`、`tests.test_factory_release_checks` |

例如，修改共享功能后先运行两项相关测试模块，再运行全套测试。

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_independent_shared tests.test_independent_home
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

## 一套开发代码，两类交付

**开发者**保留整个源码树，包括实验脚本、测试、文档和整理后的证据。维护代码时在这里改动。`evidence/` 中一些文件也是构建输入，记录所需文件的校验值。修改依赖时先追溯来源，再独立复核。不要通过简单替换校验值让测试通过。

**安装用户**只需要完整的 Windows 离线包，兼容性检查包可以单独下载。按[构建指南](BUILD.md)导出时，只选取向导所需的脚本和模板。导出器会去掉开发专用的采集、旧设备连接、历史构建和实验入口，缩减部分验证记录。不要手工维护第二份安装逻辑。

[版本号](scripts/factory_version.py)、[安装说明](INSTALL.md)、[发布说明](RELEASE.md)、[包内提示](docs/portable-start.txt)及 [介质清单](MEDIA.json)需要与目标版本配套。原版精简源码基线为 `88c96db`。现行导出包含更新后的安装与驱动说明。如果改了安装器，发布前应使用新版本号并重新验证。新构建不能直接覆盖原版下载包。

## 哪些测试需要额外材料

- **单元测试和精简源码导出**只依赖本目录和开发环境。检查包只做初筛，不含 Ubuntu 系统。
- **完整安装包重建**可以从[上游原料重新构建](REBUILD.md)，也可以[复用原版七份介质](BUILD.md)。
- **ARM64 模拟**需要 QEMU（在 Windows 中模拟 ARM 电脑的程序）、模拟内核和启动文件。`py -3.12 -B -m scripts.rebuild lab --fetch` 会准备并验证这套环境。已有本地原料时去掉 `--fetch`。旧的模拟盘、私有驱动包和配对资料均未随附。
- **实机测试**必须另行准备匹配的测试设备及可用备份。完整安装会改动分区。先读[安装适用条件](INSTALL.md#适用条件)，已有独立 Ubuntu 的机器不得重复新装。

### 隔离网络模拟

如果使用新建的桌面镜像，请执行 `py -3.12 -B -m scripts.rebuild check`，它会从本轮记录中定位已验证的镜像。下面的手动示例只适用于原版介质。

[网络测试](lab/factory_network.py)在虚拟机内部连接两张虚拟网卡，只读挂载桌面镜像，不连接真实局域网。需要在本项目的 `references` 下另备以下输入。

| 相对位置 | 说明 |
| --- | --- |
| `p2/qemu/qemu-system-aarch64.exe` 及其运行库 | Windows ARM64 模拟器 |
| `p2/generic.kernel`、`p2/generic.cpio` | 与 `evidence/phase2.json` 中的记录匹配 |
| `p3/candidate/kirin-ubuntu-ram.gz` | 从七份介质中取得的内存启动镜像 |
| `jammy/jammy.squashfs` | 从七份介质中取得的桌面镜像 |

依赖齐全后在项目根目录运行。检查程序沿用模拟环境对可用磁盘空间的要求，需超过 49 GiB。此项验证地址申请、路由和断开流程。DNS 调用由测试程序模拟，无法验证实际 Wi-Fi 射频、厂商驱动或真实互联网。

```powershell
.\.venv\Scripts\python.exe -m lab.factory_network .\references\jammy\jammy.squashfs
```

## 历史代码和隐私边界

`docs/01` 至 `docs/58` 系列文档记录各阶段研究。22.04 Daily、旧的可写 System、24.04 自管桌面和标准桌面实验有不同的启动方式。请勿根据旧菜单编号操作。参考[移植思路](docs/32-porting-plan.md)、[模拟记录](docs/31-lab-history.md)和[分阶段实测记录](docs/57-return-seven.md)。

`scripts/` 保留了维护、迁移、恢复和旧版本退役工具。部分工具只对当时登记的设备有效，不能用到其他机器。根目录的两个历史 Windows 快捷脚本依赖原设备连接配置，新设备请从安装说明开始。禁止在真实设备上使用模拟网络、测试密钥、故障注入或模拟盘初始化脚本。模拟机只接入项目内可丢弃的文件，不接入物理盘、用户目录和真实局域网。

本地 `references/`、`logs/`、`L420-Data/` 和 `.venv/` 不属于源码。分享变更前检查文件列表和实际内容，去除主机地址、设备标识、口令、密钥、原始日志、厂商二进制文件和用户备份。请勿直接压缩整个工作目录。
