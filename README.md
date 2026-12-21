# L420 Setup

在华为擎云 L420D 上保留原厂 UOS，并安装独立的 Ubuntu 22.04 ARM64 桌面。社区项目，预发布测试。适用于愿意备份、能自行恢复系统的测试者。

## 先选对下载项

从本仓库的 **Releases** 进入版本页，展开 **Assets**。

| 文件 | 用途 |
| --- | --- |
| L420-Check-…zip | 在 UOS 本机先做兼容性初筛，纯文本脚本，不联网、不改盘 |
| L420-Setup-…win-x64.zip | 在 Windows 完整解压后运行 L420-Setup.exe。含桌面和维护介质 |
| SHA256SUMS.txt | 核对下载是否完整 |

GitHub 自动生成的 Source code 只含代码。若版本页仅提供检查工具，就暂时只做初筛。用 PowerShell 运行 `Get-FileHash .\L420-Setup-*.zip -Algorithm SHA256`，逐字核对对应版本的摘要。程序尚未签名，请勿关闭系统保护。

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

## 已知范围

需要一次内存维护启动以便离线缩小 Data。系统保留原厂内核，桌面用软件渲染。休眠、交换区和全系统自动升级未启用。浏览器、Codex、代理和指纹登录不在基础安装范围。请勿自行替换原厂内核或无线客户端。

详见[测试范围](RELEASE.md)、[故障处理](TROUBLESHOOTING.md)和[随包说明](docs/portable-start.txt)。

## 构建

Windows x64、Python 3.12（含 Tk 和 pip），将核验过的七份介质放在同一目录。可使用已解压完整包内的 media，文件名、字节数、SHA-256 见 [MEDIA.json](MEDIA.json)。介质不在 Git 仓库中，源码本身不能生成这两份基础镜像。

```powershell
py -3.12 -I scripts/make_portable.py --source "D:\L420\media" --output references\new-kit
```

脚本按锁定版本及哈希安装 Windows 构建依赖，自动解压自检，输出目录必须全新。可用 --wheels 指定已准备的依赖目录。请勿把本地介质或备份提交到 Git。
