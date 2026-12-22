# L420 Setup

在华为擎云 L420D 上保留原厂 UOS，并安装独立的 Ubuntu 22.04 ARM64 桌面。社区项目，预发布测试。适用于愿意备份、能自行恢复系统的测试者。

> **[下载 Windows 离线安装包和 UOS 检查工具](https://github.com/TsuruHuang/L420-Linux/releases/tag/v4.6.1-rc.1)**。建议先在 UOS 检查兼容性。已有第八分区的机器请勿运行安装向导。

## 先选对下载项

从本仓库的 **Releases** 进入版本页，展开 **Assets**。

| 文件 | 用途 |
| --- | --- |
| L420-Check-…zip | 在 UOS 本机先做兼容性初筛，纯文本脚本，不联网、不改盘 |
| L420-Setup-…win-x64.zip | 在 Windows 完整解压后运行 L420-Setup.exe。含桌面和维护介质 |
| [kirin-l420d-uos1050-v1.zip](https://github.com/TsuruHuang/L420-Linux/releases/download/v4.6.1-rc.1/kirin-l420d-uos1050-v1.zip) | 可选的 L420D 原厂驱动补充包（9.82 MiB），含无线、蓝牙和声音组件 |
| SHA256SUMS-full.txt | 核对完整包和检查包，SHA256SUMS.txt 仅列出检查包 |

GitHub 自动生成的 Source code 只含代码。用 PowerShell 运行 `Get-FileHash .\L420-Setup-*.zip -Algorithm SHA256`，逐字核对对应版本的摘要。程序尚未签名，请勿关闭系统保护。

## 如何使用原厂驱动补充包

**通常无需下载。** 向导默认从这台 L420D 的 UOS 读取驱动。若要使用上表中的 UOS 1050 补充包，请按以下步骤操作。

1. 在 Windows 上解压完整安装包，找到 `L420-Setup.exe`。
2. 将 `kirin-l420d-uos1050-v1.zip` 放在与 `L420-Setup.exe` 相同的文件夹中。**补充包不要解压或改名。**
3. 启动向导，它会自动识别并校验补充包。若文件放在其他位置，点击「选择补充包…」手动指定。仍需连接目标机的 UOS 完成兼容性检查。

若提示补充包不完整或版本不匹配，可将它移出安装目录，重新启动向导，改用本机 UOS 的驱动。

补充包的校验值单独列在下方。在补充包所在文件夹打开 PowerShell，运行 `Get-FileHash .\kirin-l420d-uos1050-v1.zip -Algorithm SHA256`，核对结果（不区分大小写）。

```text
3a13fa9b7d13cf9191cc6770fdfd30a66b0e8252e66c2a0d1e659db4a9527447
```

## 遇到问题

完整安装包和检查包都能离线查看[故障案例手册](AI-HELP.md)。先按第 0 节判断当前阶段，再按症状找编号。求助时复制[提问模板](AI-REPORT.txt)，只附对应案例和去掉个人信息的报错。写盘状态不明时请保持供电和连接，停止操作，参看 S05。

## 适用条件

- Windows 10/11 x64 电脑与 L420D 同一可信局域网。需要 UOS 管理员账号、原厂内核和匹配的驱动。**同为麒麟 9006C 不代表一定兼容**。
- 只面向匹配的 UOS 七分区设备。需要 4 KiB 扇区，Data 总容量大于 144 GiB，可用超过 68 GiB。已有独立 Ubuntu、改过启动菜单、分区有空洞或用途不明时请停止，切勿删除分区来通过检查。
- 提前把重要文件另存一份，确认能恢复 UOS。Windows 另备可写空间，向导按实测容量提示，保留至少 8 GiB 余量。自动备份覆盖 Data、启动分区、EFI、原启动文件和分区表，不覆盖整个硬盘。备份绑定当前 Windows 用户，未提供一键还原。
- 两台机器全程接电，避免睡眠或切换网络，L420 电量至少 65%。缩容中断可能丢失数据。第一次在未经验证的机器上使用，建议只做前两项检查。

## 安装顺序

1. 可先在 UOS 终端进入检查工具的解压目录，以普通用户运行 `python3 -ISB factory_readiness.py`。所有项目为 match 才通过初筛。无需给脚本管理员权限。
2. 在 Windows 完整解压安装包，运行向导。原厂文件默认从你的 UOS 读取。按向导在 UOS 开启 SSH，核实完整主机指纹后输入密码。检查阶段不会改动目标盘。
3. 确认兼容性和备份位置。输入 `STAGE` 会将镜像放入 Data 并添加两个启动项。保存工作后手动重启，**先选 Ubuntu 22.04 Install RAM**。用临时密码登录，在右上角连回原 Wi-Fi，按 Ctrl+Alt+T 输入 `kmaint`，保持窗口打开。
4. 回 Windows 核对新的主机指纹，输入维护环境临时密码。向导在内存试装并备份、解密读回。确认备份后输入 `INSTALL` 才会缩小 Data 并创建 48 GiB 的第八分区。等待向导确认写盘和读回成功。
5. 保存工作、保持接电，手动重启选 **Ubuntu 22.04 Independent**，为 ubuntu 账户设正式密码。登录后连接 Wi-Fi，等约一分钟，在终端运行 `kcheck`。试播声音，打开网页，保存文件，正常关机再开机检查。
6. 保留整个 L420-Data 目录，勿分享。向导不自动重启。启动菜单超时仍进 UOS。

## 可选文件共享

从 **v4.6.1-rc.1** 安装 Ubuntu 后，打开 Ubuntu 的终端，按需选择以下命令。两项功能初始关闭，开启时可能提示输入 Ubuntu 登录密码。

| 命令 | 效果 |
| --- | --- |
| `kshare on` | 在 Ubuntu 主目录打开 `Shared`，同时启用开机挂载。在 UOS 可打开 `/data/Shared` |
| `kuos on` | 开启 `Shared` 和 Ubuntu 主目录下的 `UOS Home`，同时启用开机挂载 |
| `kuos off` | 关闭 `UOS Home`，保留 `Shared` |
| `kshare off` | 关闭两个入口和开机挂载，保留文件 |
| `kshare status` / `kuos status` | 查看当前状态和开机设置 |

两个系统访问的是 Data 分区上的同一份文件，修改和删除都会直接生效。`UOS Home` 还可以读写原厂账户的其他个人文件，开启前请确认需要这一权限。UOS 和 Ubuntu 的账户需使用相同的用户及组编号 `1000`。若有重名文件或目录，请先保留原有文件并核对提示。若提示目录仍在使用，请关闭其中的文件和终端后再试。

## 已知范围

需要一次内存维护启动以便离线缩小 Data。系统保留原厂内核，桌面用软件渲染。休眠、交换区和全系统自动升级未启用。浏览器、Codex、代理和指纹登录不在基础安装范围。请勿自行替换原厂内核或无线客户端。

详见[测试范围](RELEASE.md)、[故障处理](TROUBLESHOOTING.md)和[随包说明](docs/portable-start.txt)。

## 构建

开发者请从 [main 分支的完整开发工程](https://github.com/TsuruHuang/L420-Linux) 开始。可以按[重建指南](https://github.com/TsuruHuang/L420-Linux/blob/main/REBUILD.md)从上游原料构建基础镜像，或按[快速构建指南](https://github.com/TsuruHuang/L420-Linux/blob/main/BUILD.md)复用七份介质。

以下命令仅适用于已导出的精简安装器源码。Windows x64、Python 3.12（含 Tk 和 pip），将核验过的七份介质放在同一目录。可使用已解压完整包内的 media，文件名、字节数、SHA-256 见 [MEDIA.json](MEDIA.json)。精简安装器源码需要外部提供已核验的介质。

```powershell
py -3.12 -I scripts/make_portable.py --source "D:\L420\media" --output references\new-kit
```

脚本按锁定版本及哈希安装 Windows 构建依赖，自动解压自检，输出目录必须全新。可用 --wheels 指定已准备的依赖目录。请勿把本地介质或备份提交到 Git。
