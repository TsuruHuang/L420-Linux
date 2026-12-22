# UOS 更新为什么停在备份之后

> 历史研发记录。旧编号、设备状态和操作授权仅适用于当时的测试。请从[安装说明](../INSTALL.md)或[开发指南](../DEVELOPMENT.md)开始，勿照搬旧版写盘或恢复命令。

2026-12-21 UTC，工程基线 `816a14c`，本次是一次性只读检查与内存模拟。Windows 通过当前 kssh 核实 Ubuntu 22.04 Independent、三个卷身份和八个分区边界。未执行 UOS 程序、系统还原、更新、改盘或重启。

## 实机

- 上一次 UOS 启动的日志显示 ABRecovery 挂载第四卷并启动 rsync，之后生成启动菜单、结束挂载，继续准备更新。第三卷 25 GiB，已用约 6523 MiB。第四卷 12 GiB，已有系统文件，已用约 7046 MiB，普通用户可用约 4290 MiB。未验证文件完整性或能否回退。
- 升级器计划更新 94 个包、新装 2 个、移除 92 个，包括 dde、dde-control-center、dde-file-manager、startdde。两次 `system_upgrade` 均以 `removeDDE` 失败。没有证据说明此次拦截是分区不等大所致。
- 读取 UOS 主区的软件包状态与 Data 上的更新清单。pulseaudio 要求 libpulse0 精确匹配 12.2.54-deepin1，系统更新提供 12.2.102-deepin1，清单未列出配套的 pulseaudio 更新。libavcodec58 要求 libavutil56 精确匹配 7:4.1.9.12-deepin12，系统更新将后者升到 7:4.4.2.10-deepin10，前者的新版列在安全更新中。仍需核对厂商渠道和版本策略。

## 离线模拟

在隔离网络和挂载环境中用内存临时目录，复制已安装状态，按 UOS 缓存清单匹配 553 个不同的软件包与目标版本组合，补充索引中尚未安装的候选包。Ubuntu APT 2.4.15 普通权限、只模拟、禁止下载。系统更新范围模拟升级 94 个、新装 3 个、移除 92 个，含 dde。新装数比原日志多 1。合并系统和安全更新仍拟移除 82 个包，含 dde。仅为冲突复现，未重现厂商全部源优先级和策略。六次计算均退出 0，临时目录清理后程序报告结束，Windows 外层返回 128，未重发。再次核对无 apt-get 进程，内存临时卷占用回到 19 MiB，六个受保护卷只读，Shared 和 UOS Home 挂载正常，在用卷错误计数为零。

## 适用范围

[统信分区说明](https://faq.uniontech.com/desktop/sysmain/other/916f)描述默认主备等大。[官方备份失败排查](https://faq.uniontech.com/desktop/sysmain/upgrade/b42f)涉及复制、空间与引导等故障。未找到同机型缩小 Rootb 后保留备份并升级重启的公开实测。按[本机恢复包记录](45-oem-compat.md)，原厂系统最后写入位置约 24.016 GiB，16 GiB 主区不能直接按原位置还原。
