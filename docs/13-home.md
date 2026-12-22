# 13 · Ubuntu 个人目录跨重启保存

> 历史研发记录。旧编号、设备状态和操作授权仅适用于当时的测试。请从[安装说明](../INSTALL.md)或[开发指南](../DEVELOPMENT.md)开始，勿照搬旧版写盘或恢复命令。

**L420D 实机验证通过，2026-12-16**　第一次启动 Workspace，用户在个人目录创建 `proof.txt` 并读出 `5827`。现场用 `df -h .` 确认所在文件系统来自 `/dev/loop` 设备。通过本机 `exit` 正常重启，再选 Workspace，没有重写文件，仍能用 `cat proof.txt` 读出 `5827`。该结果来自用户现场回报。它验证了正常重启后的个人文件保留。未测试断电、休眠、加密、不同内核升级后读回或整个根目录的持久化。

## 开机和退出

1. 如果刚才在 UOS 中使用过休眠，先回 UOS 恢复原会话并正常关机。试用期间保持供电，避免合盖休眠和长按电源。
2. 在开机菜单选择 `Ubuntu 24.04 Workspace`。出现 `KIRIN INPUT` 后 90 秒内按回车。系统先检查磁盘。确认看到 `KIRIN HOME - /home/ubuntu is persistent` 后，再在个人目录保存测试文件。
3. 命令提示符里的 `~` 就是个人目录 `/home/ubuntu`。可用 `pwd` 查看现在所在的位置。可离线使用，联网按[无线说明](12-network.md)在本机输入 `wifi`。无线密码每次启动都需要重新输入。
4. 先保存工作，关闭 Windows 远程窗口。在 L420 本机输入 `exit` 后等待 `Storage safely closed` 和自动重启。开机默认回 UOS，想读回 Ubuntu 文件需要再次选择 Workspace。若出现 `Shutdown paused`，请保持电源连接，记录屏幕，先不要强制关机。

**使用边界**　只有个人目录放在内置盘上。文档、项目和安装在这个目录内的工具可以保存，`/tmp`、系统目录和系统级软件包仍在内存中。Network 和 Terminal 保留作回退，两者都不挂载这个个人目录。Workspace 复用 Network 的 Ubuntu 启动包和无线驱动，只额外加载约 7 KB 的启动文件。

**隐私**　目前现场按回车即可进入普通用户，个人目录没有加密。仅放测试文件，勿在这里登录真实开发账号、保存密钥或敏感资料。Windows 远程连接仍要求核对本次身份，且只允许预先绑定的电脑使用密钥登录。

## 数据位置和保护

* **UOS 实机**　Data 分区的顶层属于普通用户。UOS 已把同一分区内管理员专用的 `/data/root` 映射到 `/root`，两处经设备和文件编号核对相同。使用该目录下新建的 `.kirin-ubuntu-v1/home.img`，大小 16 GiB。外层目录只允许管理员进入，文件只允许管理员读写。没有调整分区、格式化物理设备或占用 Rootb。
* **分配空间**　仅针对独占新建的普通文件，使用 [mke2fs](https://man7.org/linux/man-pages/man8/mke2fs.8.html) 在文件内部建立 ext4 文件系统。首次初始化后文件长度为 16 GiB，但实际分配少约 384 MiB。核对设备、文件类型、身份、权限和内部文件系统后，补齐预留空间，再只读检查。不能对已有个人文件重新执行创建。
* **Ubuntu 启动**　检查启动参数、交换区是否启用、分区边界、交换区正常标志及编号、[ext4 状态和编号](https://docs.kernel.org/filesystems/ext4/super.html)。如果不匹配则停止。首先用 [ro,noload](https://www.kernel.org/doc/html/latest/admin-guide/ext4.html) 只读打开外层文件系统，避免加载日志。检查管理员目录、镜像、内部文件系统状态，并以 `e2fsck -fn` 只读检查。全部通过后卸载并再次核对，才以可写方式挂载 Data。通过 [loop](https://man7.org/linux/man-pages/man8/losetup.8.html) 把镜像文件当作磁盘，只将个人目录交给普通用户。外层挂载点在仅管理员可进入的目录里。
* **关机**　退出本地终端会结束试用用户的其余进程，刷新写入，按个人目录、镜像设备、外层分区的顺序解除使用，再检查外层文件系统。异常掉电可能同时影响内外两层。外层挂载有真实写入风险。未验证真正休眠与异常断电后的恢复，未改 UOS 的休眠设置。发现冲突不会清空交换区或尝试自动修复。

## 如何复核

**Windows 模拟**　`python -m lab.home_check` 使用独立磁盘文件和无网 ARM64 虚拟机。按照实机权限布局模拟 Data，内部文件为 128 MiB。两个不同内核先后写入和读回，确认个人文件保留、临时文件消失、普通用户不可进入外层目录，Data 之外各区域指纹不变。分别模拟休眠标记、上次未正常关闭及磁盘身份不符，三次均停止，整盘指纹不变。模拟只检验程序逻辑，不能证明华为引导、实盘断电恢复或长期可靠性。

**实机维护**　校验记录见 [home.json](../evidence/home.json)。私有缓存 `references/network/home/` 包含设备清单及启动附件，不可公开或覆盖。已有 Windows 原厂启动文件备份不包括个人目录。回到 UOS 并启用 SSH 后，可在 Windows 运行以下只读核验。

```powershell
$target = Read-Host 'UOS 用户名@地址'
$stock = '<本机启动备份目录名>'
python -m scripts.home_host $target --password --mode verify
python -m scripts.trial_host $target --password --profile home --verify $stock
```

如需撤销 Workspace 菜单，把最后一行的 `--verify` 换成 `--remove`。该操作仅移除经核验的附加菜单和启动附件，**不会删除 16 GiB 个人目录文件**。撤销后才能按网络版文档继续回退。原有资料的备份和恢复需要另行安排。
