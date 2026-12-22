# 11 · 先打通局域网远程操作，再验证 Wi-Fi

> 历史研发记录。旧编号、设备状态和操作授权仅适用于当时的测试。请从[安装说明](../INSTALL.md)或[开发指南](../DEVELOPMENT.md)开始，勿照搬旧版写盘或恢复命令。

**阶段更新**　本文记录部署前的模拟过程。实机后续见[网络版](12-network.md)。

**用户无需手动下载。** L420 按只有局域网处理。外部下载都在 Windows 上完成。Windows 负责核验、打包和传送，Ubuntu 接收后核对内容，在本地安装。仅有一次网站响应不能证明设备能访问外网或软件仓库。

## 已准备好什么

| 内容 | 来源和验证结果 |
|---|---|
| 远程登录与传文件 | 已在核验过的 Ubuntu 24.04 ARM64 系统包中找到 OpenSSH 服务端、客户端和 SFTP 组件。SSH 用于登录并执行命令，SCP 用于传文件。当前真机的 Ubuntu 尚未启用服务 |
| 无线工具包 | Windows 本地 `references/offline-net/wireless.tar`，1,884,160 字节。含 `iw`、`rfkill`、`wpasupplicant`、`wireless-regdb`、三项 libnl 库和 `libpcsclite1`。用途是检查无线设备、开关和连接条件，不能替代设备专用驱动 |
| 软件来源 | [Ubuntu 官方 ARM64 软件仓库](https://ports.ubuntu.com/ubuntu-ports/)的 noble 和 noble-updates 已签名索引快照。Windows 验证签名和索引，再逐包核对大小与 SHA-256 指纹。版本及结果见[记录](../evidence/offline-net.json) |
| 设备专用材料 | [原厂实机调查](01-target.md)确认 UOS 绑定 `hi110x_pci`、`plat_1105`，有 `hw-kv-conn` 包及 `/vendor/firmware/hi1105/pilot/`。固件是给芯片运行的小程序。这些文件不在上述八个软件包中，后续从本机 UOS 按清单核对，不拷贝无线密码或整套用户目录 |

## Windows 模拟结果

在原有线镜像副本上附加一次性测试入口，分别运行 ARM64 内核 6.8 和 7.0。每次重新生成测试用密钥，从模拟机直接输出取得服务端公钥，严格核对身份。宿主只在本机回环地址临时转发端口，来宾无默认路由。使用密钥登录普通用户，验证用户编号 1000，传入离线包并在两端比对指纹。模拟机中的独立测试脚本再次验证内置的预期指纹和每个包后，执行本地安装。两次 `dpkg --audit` 均未发现未完成安装，三个无线工具均通过版本检查。没有验证真机 5.4 内核上的远程服务、无线驱动加载或连接。

从 Windows 项目根目录运行以下命令。已有缓存时第一行只核对缓存，缺件时才下载。两次模拟均不需要 L420 在线。

```powershell
python -m scripts.offline_net --fetch
python -m lab.remote
python -c "from lab.remote import run; run('aws')"
```

测试用 SSH 服务关闭了口令登录、管理员远程登录和端口转发。配置见[测试配置](../trial/ssh-local.conf)和 [Ubuntu OpenSSH 说明](https://ubuntu.com/server/docs/how-to/security/openssh-server/)。远端普通账号没有系统安装权限。验证安装由虚拟机本身完成，实机另行设计受控安装流程。不要在 L420 运行 `lab/` 里的脚本。

## 实机下一步

1. 从有线版本继续，用 Windows 专用公钥和经过核验的主机身份开放普通用户远程终端。只允许局域网连接，断网时保留本地键盘登录。先验证远程命令、双向传包与正常退出。
2. 接着检查原厂无线启动次序、Hi1105 固件请求路径和配置。启动同一套 Ubuntu 时保留有线回退，先确认无线网卡出现，再测关联路由器、获取地址和内网传输，最后拔网线、接电源复测。
3. 在同一套 Ubuntu 验证无线、有线和离线三种情况，保留原厂 UOS。再移除重复的临时入口。此前保持当前可用的试用版本，避免一次失败就失去回退方式。
