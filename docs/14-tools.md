# 14 · 在 L420D 运行开发工具

> 历史研发记录。旧编号、设备状态和操作授权仅适用于当时的测试。请从[安装说明](../INSTALL.md)或[开发指南](../DEVELOPMENT.md)开始，勿照搬旧版写盘或恢复命令。

**2026-12-16 实机**　Workspace 同时使用了内置 Wi-Fi 和 16 GiB 个人目录。Windows 经 `wlan0` 登录，回程也走无线，未发现扩展坞网卡。读到了上次保存的测试值，未启用交换空间，普通用户不能进入存放 UOS 数据分区的目录。1,884,160 字节的测试包往返一致。随后通过内网传入 201,420,800 字节的开发工具包，在 L420 复核校验值并以普通用户安装到 `~/kirin-tools-v1`。没有修改系统软件库、启动文件或 UOS 默认选项。

## 直接使用

优先在 Windows 双击[打开 Ubuntu.cmd](../打开%20Ubuntu.cmd)。完成[身份核对](12-network.md)后，远程终端会自动找到这些命令。也可以在 L420 的 Workspace 本地终端输入以下一行，每次新开本地终端都要执行，开头的点和空格要保留。

```sh
. ~/kirin-tools-v1/env
```

现在可以运行以下离线命令。Git 用来保存和查看代码版本，rg 用来搜索文字。Codex CLI 是 Codex 的命令行工具。最后一条让 Codex 在隔离环境里执行一个本地计算，输出应为 42。

```sh
git --version
rg --version
codex --version
codex sandbox -- python3 -c 'print(6*7)'
```

**当前限制**　现场按回车就能进入这个用户，个人目录未加密。只放测试文件，暂时不要登录账号、保存令牌或密钥。未连接模型服务，也没有安装桌面版。Git 只提供本地核心工具和初始化模板，未配齐网络传输、Perl 辅助脚本或手册。启动系统仍在内存中，只有个人目录保存到内置盘。退出前先保存工作，关闭远程窗口，再在 L420 本机用 `exit` 正常重启，详见[保存与退出](13-home.md)。

## 可重复验证

* **Windows 来源**　[OpenAI 发布的 ARM64 Linux 包](https://github.com/openai/codex/releases/tag/rust-v0.178.0)按 GitHub 发布附件的 SHA-256 核对。Git 来自 [Ubuntu ARM64 仓库](https://ports.ubuntu.com/ubuntu-ports/)，Windows 验证已保存的发行签名、索引和软件包。具体版本与摘要见[记录](../evidence/toolkit.json)。所有外部材料都由 Windows 下载。
* **模拟机**　`python -m scripts.toolkit --fetch` 准备依赖，`python -m lab.toolkit_check` 在无网 ARM64 模拟机中使用一次性磁盘。第一次安装后建立示例 Git 提交，退出并确认安全卸载。第二次换一个内核，启动包不再附带开发工具，从个人目录重新运行工具并读回第一次的提交。比较模拟 Data 之外的区域，要求内容不变。
* **实机**　`python -m scripts.network_client path` 核对无线回程和个人目录，`home` 核对原有测试文件，`check-tools` 复测开发工具。使用上次已配对的地址。仅首次安装时使用 `install-tools`，若已有同名目录或链接就停止，不覆盖。切勿为了复测而删除个人文件或重新创建镜像。
* **待验**　工具安装后尚未再重启实机。下次正常进入 Workspace 时直接复测即可。没有测试整机断电、休眠恢复或真实模型任务。
