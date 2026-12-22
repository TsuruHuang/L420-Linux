# 从源码重建 Ubuntu 安装介质与模拟环境

目标为 L420D 的 Ubuntu 22.04 Independent 主线。解压完整开发源码即可开始，无需克隆 Git 仓库，无需原作者的机器、旧发布包、成品镜像或虚拟磁盘。Windows 负责获取和核验原料。所有 Linux 安装和磁盘写入只发生在本工程新建的模拟文件中。

## 第一次使用

在 Windows x64 上准备 64 位 Python 3.12，包含 pip 和 Tk。需要 Windows 自带的 tar 和验签工具 gpgv。安装了 Git for Windows 时可直接复用它附带的 gpgv，也可单独安装 GnuPG 并将 gpgv 加入 PATH。构建不调用 Git 命令。使用本地 NTFS 分区，路径宜简短，避免逗号、目录链接、网络盘和同步盘。完整运行建议预留 80 GiB，内存建议至少 16 GiB。关闭占用大量内存的应用，然后在解压目录中打开 PowerShell。无需管理员权限。

### 已有原料包

下载 [main 分支完整开发源码](https://github.com/TsuruHuang/L420-Linux/archive/refs/heads/main.zip)、[离线构建原料包](https://github.com/TsuruHuang/L420-Linux/releases/download/v4.6.1-rc.1/L420-build-inputs-rc1.zip)和[原料包 SHA-256 校验表](https://github.com/TsuruHuang/L420-Linux/releases/download/v4.6.1-rc.1/SHA256SUMS-build-inputs.txt)。先解压源码。发布页自动生成的 `Source code` 对应旧版精简安装器，缺少重建脚本。

已有本地原料可直接复用，参见[另一份本地缓存](#另一份本地缓存)。也可以[只下载源码，联网补齐原料](#只有源码)。只想安装 Ubuntu 请看[安装说明](INSTALL.md)。

将 `L420-build-inputs-rc1.zip` 与源码目录并排放置。它是单独保存的上游原料，未包含 L420 的成品镜像或设备资料。无需解压原料包。在源码根目录运行以下命令，每条成功后再执行下一条。

```powershell
py -3.12 -B -m scripts.rebuild inputs --bundle ..\L420-build-inputs-rc1.zip
py -3.12 -B -m scripts.rebuild test
py -3.12 -B -m scripts.rebuild all
```

原料包的 SHA-256 为 `430af0de71d1bcb0efd3d2dce7d87f4b9196618e2ff873410992ebb2cddaf7b0`，共 1,734,202,784 字节。程序逐项检查名称、大小和 SHA-256，不解压陌生路径。此路线完全离线。系统 Python 和 gpgv 需预先安装。

### 只有源码

仅运行以下两条命令。加上 `--fetch` 才允许 Windows 联网，第一条只准备开发测试依赖，第二条补齐剩余原料。所有模拟机均不接入真实网络。项目会自动创建临时 Python 环境并在结束后移除。

```powershell
py -3.12 -B -m scripts.rebuild test --fetch
py -3.12 -B -m scripts.rebuild all --fetch
```

首次完整运行需取得约 1.61 GiB 的外部原料。原始文件来自 Ubuntu、7-Zip、QEMU Windows 发行站和 Python 包索引。工具逐项验证后才使用。下载失败时可以重复同一条命令，已验证的文件会被复用。历史云镜像、签名文件、软件源索引和软件包可能下架或更新。工具会尝试固定批次、[Ubuntu 历史快照](https://snapshot.ubuntu.com/)等候选地址，不接受不同内容的新版文件。若找不到原字节，使用上面的离线输入包补齐。纯联网获取能力受上游保留情况影响。

### 另一份本地缓存

若另一份完整构建的 `references` 仍在，使用 `--cache` 指向它。只会读取清单里的原始材料，不会导入其中的旧模拟盘、安装包和镜像。当前目录里有同名异内容文件时会报错，避免静默覆盖。也可以加 `--bundle` 补齐旧缓存，或在允许联网时加 `--fetch` 只取缺项。

```powershell
py -3.12 -B -m scripts.rebuild inputs --cache ..\previous\references
py -3.12 -B -m scripts.rebuild all
```

输入齐全后可执行 `py -3.12 -B -m scripts.rebuild inputs --save-inputs` 保存一份仅含清单原料的 ZIP。目的地是 `references/L420-build-inputs-rc1.zip`，已有同名文件时会拒绝覆盖。请将它与源码分开备份。对外分发前需另行核对上游许可及对应源码义务。

## 分步复现与定位问题

`all` 顺序执行模拟、启动镜像、桌面安装和导出、检查及打包。若希望逐步检查，可以把 `all` 换成下表命令。从已准备好输入的目录开始。不要在同一目录并行运行多个构建。

| 命令末尾的参数 | 实际操作 | 检查结果 |
| --- | --- | --- |
| `inputs` | 只准备并核对 1,216 个原始文件 | 完整目录缺项数为 0，或已从本地和允许的来源补齐 |
| `test` | 用固定的 22 个 Python 安装包跑开发测试 | 最后显示 OK |
| `lab` | 从安装程序提取 QEMU，构建两种 ARM64 内核启动环境 | 6 份文件和输入记录的校验值匹配，16 个模拟场景通过 |
| `ram` | 重建内存启动镜像，验证两套内核的终端、虚拟网线和无人操作时的回退 | `references/rebuild/ram.json` |
| `desktop` | 让 ARM64 模拟机离线安装桌面，以只读方式重新打开模拟盘并导出 | `references/rebuild/install.json` 和 `desktop.json` |
| `check` | 只读加载新桌面，验证虚拟网络，再模拟安装到 48 GiB 的临时空盘并重新打开检查 | 网络、create 和 verify 均通过 |
| `package` | 再执行上述检查，导出带新镜像校验值的独立版本，生成 Windows 向导并在解包后自检 | `references/rebuild/kit-*/assets` |

每个阶段都需前置阶段已完成。模拟器单独验证可从空目录执行 `py -3.12 -B -m scripts.rebuild lab --fetch`，无需下载 22.04 桌面包。打包前会重新检查新介质。需要开发环境常驻时，可用[开发指南](DEVELOPMENT.md)里的虚拟环境命令，把离线依赖目录设为 `references/factory-win/wheelhouse`。

桌面安装时间较长。另开 PowerShell 即可查看本次的最近几行进度。

```powershell
Get-ChildItem .\references\jammy\build-*\console.log |
  Sort-Object LastWriteTime -Descending | Select-Object -First 1 |
  Get-Content -Tail 5
```

系统用 `references/rebuild` 中的记录区分已完成的阶段。正常重试时会复核关键文件并复用完成的步骤。中断留下不完整文件、源码或构建脚本已变更、需要全新复测时，另解压一份干净的源码，用 `--cache` 复用上一份原料。不要手工改校验值或覆盖现存镜像。单独修改安装器可在新目录复测。每次生成的本地套件按桌面镜像校验值命名，已有同名目录时会停止。

## 两份镜像如何产生

- **内存启动镜像** `kirin-ubuntu-ram.gz` 使用 Ubuntu Minimal 24.04 ARM64 的 20261211 批次、Ubuntu Base 24.04.5 中的运行库和 BusyBox 小工具，加入项目自己的启动逻辑。它负责早期启动，安装后的主系统仍是 Ubuntu 22.04。为复现发布版，[bootstrap](trial/bootstrap) 保留当时的两个源码文件。后续开发的远程和个人目录脚本仍留在 `trial/`。原版镜像必须与 [MEDIA.json](MEDIA.json) 逐字节匹配。
- **桌面镜像** `jammy.squashfs` 以 Ubuntu 22.04 ARM64 服务器根文件包 20261213 批次为底。按签名索引和 [1,145 项软件包清单](evidence/jammy-lock.json) 离线安装其中 1,144 项，包含图形桌面、简体中文和输入法。`tree` 留给模拟安装测试。要求系统内有 1,726 项已安装软件，核对桌面组件版本、软件包状态、文件系统和卸载结果。导出时排除机器标识、主机密钥、下载缓存、日志和模拟专用文件。时间戳等内容可能变化，不能承诺与旧版逐字节一致。
- **配套原料** [重建清单](evidence/rebuild-inputs.json) 固定其余 71 个文件。[工具清单](evidence/rebuild-tools.json) 固定解包后的 117 个程序和动态库。[模拟记录](evidence/phase2.json) 和 [原版桌面记录](evidence/jammy-apt.json) 用于独立交叉核对。

重建成功后，`kit-*/assets/` 内有完整包、检查包和校验表。`kit-*/repository/` 是对应的安装器精简源码。版本号加 `+local.` 和桌面校验值前 12 位。本地版与原版各用自己的清单，未修改原版的 `MEDIA.json`。本地构建不会自动发布。

## 可选图形桌面复测

完成 `desktop` 后，`session` 可将新模拟盘复制到独立测试目录，使用一次性模拟账号两次进入 GNOME，检查用户文件读回、离线安装 tree、文件管理器和 Codex 命令行。额外需要约 10 GiB 临时空间及[固定的 ARM64 Codex 包](scripts/toolkit.py)，它不在上述原料 ZIP 和两份镜像中。若已有 `toolkit/codex.tgz` 可用 `--cache` 指向它上一级的 `references`。若没有，可明确允许下载该可选包。

```powershell
py -3.12 -B -m scripts.rebuild session --fetch
```

## 边界与保留

测试不连接 L420，不读取实机凭据，不重启电脑，不向 GitHub 写入。真实安装仍依赖目标 L420D 自带的内核、驱动和固件。模拟可验证系统构建、安装文件、虚拟启动和读写，无法代替实机的屏幕、无线、休眠和分区验收。不要在已经安装 Ubuntu 的机器上重复新装。

运行中会出现 9 GiB 安装盘、两个安装数据包、4 GiB 的导出占位文件及临时模拟盘。48 GiB 模拟盘按需占用空间，测试退出后自动移除。工具保留本轮构建记录和安装中间文件供排错。若已另存源码、原料和需要的结果，只有本次干净目录里的可丢弃测试副本可以清理。不要将整个 `references` 上传或带到实机。
