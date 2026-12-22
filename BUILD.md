# 复用原版介质构建安装包

如果手头只有开发源码，请先看[从源码重建](REBUILD.md)。其中包含两个基础镜像及 QEMU 模拟环境的构建和测试。以下是已经持有原版介质时的快速路线。

本页用于包含 `scripts/developer_kit.py` 的完整开发目录。先完成[开发环境准备](DEVELOPMENT.md#准备环境)。[安装说明](INSTALL.md)末尾的简短构建命令用于已经导出的精简源码。完整工程请使用下方命令，以免把开发工具引入安装器。

## 准备输入

进入包含本页的目录，在 PowerShell 中操作。使用 Windows x64 和 64 位 Python 3.12。按下面示例放置输入文件，输出请使用一个新名字。完整构建会暂存多份安装介质，建议预留至少 8 GiB，实际用量与缓存和文件系统有关。

选择一种输入即可。

- **完整包**　将经过核对的 `L420-Setup-v4.6.1-rc.1-win-x64.zip` 放在 `references` 下。核对来源和版本页给出的校验值。工具只读取其中的七份介质，不运行输入包内的程序。
- **已有介质**　可以直接使用已解压完整包的 `L420-Ubuntu-22.04\media` 目录。该目录应包含 [MEDIA.json](MEDIA.json) 中的七个文件，合计 1,497,675,887 字节。两份大文件分别提供桌面系统和内存启动环境，另外五份用于网络支持。

这条路线严格核对原版七份文件。重新构建的桌面镜像有独立版本号和校验清单，应使用重建流程自带的打包命令。请勿手工修改原版校验值。

## 生成并自检

在项目根目录执行以下命令之一。示例使用不同的输出名字，可以保留两次结果。

```powershell
$python = ".\.venv\Scripts\python.exe"
& $python -m scripts.developer_kit --kit ".\references\L420-Setup-v4.6.1-rc.1-win-x64.zip" --name build-01
```

如果已经解压，指定实际的介质目录。

```powershell
$python = ".\.venv\Scripts\python.exe"
& $python -m scripts.developer_kit --media ".\references\L420-Ubuntu-22.04\media" --name build-02
```

可在命令最后加 `--wheels ".\references\wheels"`，使用[开发指南](DEVELOPMENT.md)中准备的离线依赖。未指定时，构建器会在 Windows 上下载 [16 个固定版本的安装器依赖](scripts/factory-windows.txt)。L420 无需参与构建。

工具按 [factory_release.py](scripts/factory_release.py) 的清单生成精简源码，用独立 Python 环境编译安装向导，再解压运行本次生成的程序自检。它会在临时目录中生成较大的副本，结束后自动移除本次临时目录。命令不会连接笔记本、修改分区或上传文件。

成功时终端显示 `Local build verified`。以第一条命令为例，结果保存在 `references/build-01/`。

| 文件或目录 | 内容 |
| --- | --- |
| `assets/L420-Setup-v4.6.1-rc.1-win-x64.zip` | 含 Windows 向导、桌面和启动介质、说明及许可 |
| `assets/L420-Check-v4.6.1-rc.1.zip` | 在 UOS 上单独使用的兼容性检查工具 |
| `assets/SHA256SUMS.txt` | 本次构建两个下载包的 SHA-256 内容校验值 |
| `repository/` | 只包含安装器所需内容的精简源码。对完整工程做修改，再导出 |
| `github-release.md` | 根据发布说明生成的本地草稿，需按实际附件复核 |

重新编译的 EXE 及 ZIP 校验值可能变化。比较同一版本时应分别检查源码、七份输入、生成的文件清单、安装器自检及实际测试结果。不要把一次自检当作新设备安装验收。

## 只导出源码

```powershell
.\.venv\Scripts\python.exe -m scripts.factory_release sources
```

默认生成 `references/release-v4.6.1-rc.1/repository`。该目录已存在时会停止。重新开发时请另用干净的工作目录，避免覆盖已验证版本。

## 对外提供前

检查下载说明、版本号和附件与校验值是否对应。复核镜像及依赖的分发条件、对应源代码、个人信息和签名状态。请勿上传整个 `references`、本机运行记录、配对密钥、用户备份或原厂补充包。新装时的原厂组件由目标机器提供。
