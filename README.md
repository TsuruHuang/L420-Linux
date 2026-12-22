# L420 Linux

在华为擎云 L420D（麒麟 9006C）内置盘上安装可独立启动的 Ubuntu 22.04 ARM64 桌面，保留原厂 UOS 作为默认启动项。当前安装包为社区预发布版 **v4.6.1-rc.1**。

**[下载 Windows 安装包和 UOS 检查工具](https://github.com/TsuruHuang/L420-Linux/releases/tag/v4.6.1-rc.1)** · [安装说明](INSTALL.md) · [下载完整开发源码](https://github.com/TsuruHuang/L420-Linux/archive/refs/heads/main.zip) · [从源码重建](REBUILD.md)

> [!WARNING]
> 新装会缩小 Data 并创建第八分区。请先独立备份重要文件，确认可以恢复 UOS。**已有第八分区或已安装独立 Ubuntu 的设备请勿运行新装向导。** 同为麒麟 9006C 的其他机型也需单独验证。

## 我要安装 Ubuntu

先在 UOS 检查兼容性。检查通过后，读完[适用条件](INSTALL.md#适用条件)及[安装顺序](INSTALL.md#安装顺序)，再在 Windows 电脑上运行向导。普通安装无需 Python、Git 或构建原料包。

| 在[版本页](https://github.com/TsuruHuang/L420-Linux/releases/tag/v4.6.1-rc.1)展开 Assets | 用途 |
| --- | --- |
| `L420-Check-…zip` | 解压后在 UOS 终端运行 `python3 -ISB factory_readiness.py`。初筛不联网、不改盘 |
| `L420-Setup-…-win-x64.zip` | 在 Windows x64 上完整解压，打开 `L420-Setup.exe`。内含 Ubuntu 桌面和维护介质 |
| [kirin-l420d-uos1050-v1.zip](https://github.com/TsuruHuang/L420-Linux/releases/download/v4.6.1-rc.1/kirin-l420d-uos1050-v1.zip) | 可选的 UOS 1050 驱动补充包。向导通常直接从目标机读取驱动。见[校验值及放置方法](INSTALL.md#如何使用原厂驱动补充包) |
| `SHA256SUMS-full.txt` | 核对完整安装包与检查包。旧的 `SHA256SUMS.txt` 只列出检查包 |

在下载目录用 PowerShell 运行 `Get-FileHash .\L420-Setup-*.zip -Algorithm SHA256`，与对应版本的校验表逐字核对。Windows 程序尚未签名，请勿关闭系统保护。

安装保留原厂内核，桌面使用软件渲染。休眠、交换区和全系统自动升级未启用。浏览器、Codex、代理和指纹登录不在基础安装范围。文件共享初始关闭，详见[可选文件共享](INSTALL.md#可选文件共享)。

## 我要继续开发

`main` 分支包含完整开发工程。可通过本页顶部的**下载完整开发源码**获取 ZIP，或选择 **Code → Download ZIP**。不需要本地 Git 历史。**旧版 `v4.6.1-rc.1` 的 Source code 附件仍对应当时的精简安装器源码。**

| 目标 | 从哪里开始 |
| --- | --- |
| 修改代码、运行单元测试 | [开发指南](DEVELOPMENT.md)介绍项目结构和固定版本依赖。单元测试无需设备、旧镜像或配对资料 |
| 重建两个基础镜像和模拟环境 | [从源码重建](REBUILD.md)覆盖原料校验、QEMU 模拟 ARM64 电脑、制作镜像、生成安装器和自检 |
| 复用已有完整安装包或七份介质 | [快速构建](BUILD.md)与[原版介质清单](MEDIA.json) |
| 了解硬件适配和安装流程 | [七个适配包](docs/52-kirin-packages.md) · [安装流程](docs/53-factory-flow.md) · [共享目录](docs/43-shared-data.md) |

在 Windows x64 安装 Python 3.12 x64（含 Tk 和 pip），进入解压后的源码根目录。以下命令允许 Windows 下载缺少的开发依赖，在临时环境中运行测试。

```powershell
py -3.12 -B -m scripts.rebuild test --fetch
```

重建整个项目还需要 Windows 自带的 tar、验签工具 gpgv 和本地 NTFS 空间，建议预留 80 GiB。先阅读[重建指南](REBUILD.md)，再执行下方命令。它只使用项目内的模拟盘，不连接真实 L420D。

```powershell
py -3.12 -B -m scripts.rebuild all --fetch
```

**离线重建**　下载[完整开发源码](https://github.com/TsuruHuang/L420-Linux/archive/refs/heads/main.zip)和[离线构建原料包（1.62 GiB）](https://github.com/TsuruHuang/L420-Linux/releases/download/v4.6.1-rc.1/L420-build-inputs-rc1.zip)，按[校验表](https://github.com/TsuruHuang/L420-Linux/releases/download/v4.6.1-rc.1/SHA256SUMS-build-inputs.txt)核对原料包。只解压源码，把原料 ZIP 放在解压出的源码文件夹旁边，再按[离线步骤](REBUILD.md#已有原料包)重建。安装 Ubuntu 无需原料包。

构建会复用通过校验的原料。旧版上游文件可能下架，在线获取失败时可以用离线包补齐。

## 验证范围

- 开发工程使用本地原料，在 Windows 上通过 380 项单元测试和 16 项 ARM64 隔离模拟。另行验证了两次 GNOME 登录、文件读回、新桌面镜像的模拟安装和 Windows 向导自检。
- 内存启动镜像与发布版逐字节一致。重新组装的桌面镜像受文件时间、缓存和自动生成的标识影响，使用独立的本地版本号和校验清单。
- 一台 L420D 曾分阶段完成实装。第二台原厂机的完整新装和实机整盘恢复仍待验证。见[发布说明](RELEASE.md)。历史实验文档中的启动编号、迁移和恢复命令仅作研究记录。

## 遇到问题

先看[故障排查](TROUBLESHOOTING.md)和[案例手册](AI-HELP.md)。写盘结果不明时请保持供电和连接，停止操作，参看 S05。求助时可使用[提问模板](AI-REPORT.txt)，只提供机型、版本、操作阶段和脱敏报错。

请勿提交 `references/`、原始日志、主机地址、设备标识、账户凭据、原厂二进制文件或用户备份。[项目许可](LICENSE)适用于本项目源码，第三方介质、固件与工具需按各自的分发条件核对。
