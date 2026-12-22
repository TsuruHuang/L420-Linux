# L420D 内置 Ubuntu 终端使用卡

> 历史研发记录。旧编号、设备状态和操作授权仅适用于当时的测试。请从[安装说明](../INSTALL.md)或[开发指南](../DEVELOPMENT.md)开始，勿照搬旧版写盘或恢复命令。

当前可用版本是 **Ubuntu 24.04 System**，代号 linked。系统和个人目录已经可以跨重启保存。桌面尚未安装。建议保持接电，不接扩展坞，不合盖休眠。

## 开机和联网

1. 在 UOS 中保存工作，选择正常重启。在开机菜单选 **Ubuntu 24.04 System**。菜单不操作时仍会进入 UOS。
2. 看到 `KIRIN INPUT` 和 `isolated Wi-Fi, files persist` 时，在 90 秒内按回车。若屏幕被硬件日志盖住，等几秒再空按一次回车。
3. 出现 `ubuntu@kirin` 后可以直接输入命令。要联网就输入 `wifi`，按提示输入无线名称和密码。密码不会显示，也不会保存到系统盘。下次开机需重新连接。
4. 看到 `Wi-Fi connected` 后，可以在 Windows 项目目录双击 [打开 Ubuntu.cmd](../打开%20Ubuntu.cmd)。使用已配对的电脑无需重复抄写指纹。如提示服务器身份改变，请先核对，别跳过检查。

## 在哪里保存文件

建议把项目放在 `/home/ubuntu`，也就是默认打开的个人目录。系统目录 32 GiB，个人目录 16 GiB，互相独立。`/tmp` 和 `/run` 每次关机都会清空。个人目录未加密，使用本机键盘就能进入测试账号，暂时不要保存重要数据或真实凭据。

下面的命令每行执行一次，可以检查开发工具。它们不需要访问互联网。

```sh
python3 --version
git --version
codex --version
```

## 退出和回到 UOS

先保存工作，关闭 Windows 远程窗口。Windows 窗口里的 `exit` 只会断开远程登录。**在 L420 本机输入 `exit` 会结束 Ubuntu 并重启。** 等待 `Storage safely closed`，别在只显示 `read only` 时关机。让菜单默认进入 UOS。如果要继续远程维护，再在 UOS 终端执行 `sudo systemctl start ssh`。

若出现 **Shutdown paused** 或 **KIRIN STOP**，保持接电，拍下最后几行，尤其是 system 或 home。不要反复试启动或强制关机。
