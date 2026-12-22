# Independent · 蓝牙、声音、指纹和外屏

> 历史研发记录。旧编号、设备状态和操作授权仅适用于当时的测试。请从[安装说明](../INSTALL.md)或[开发指南](../DEVELOPMENT.md)开始，勿照搬旧版写盘或恢复命令。

2026-12-19 UTC，前一次[外设检查](36-independent-hardware.md)之后，用户再次启动 Independent 并运行 kssh。两份文件和数据库复核通过，系统启动计时 22.234 秒。以下改动在这次开机中完成。[实机结果和脚本摘要](../evidence/partition-devices.json)均不含外设标识和私人文件。

**安装后的整机重启**　系统启动计时 24.996 秒，旧文件校验及 SQLite 检查通过，内存耗尽和分区错误均为零。功放在约 39 秒启动，用户听到声音，仍有 DSP 提示。蓝牙在约 51 秒完成初始化，控制器已开启，保留一条配对记录。未核对外设自动重连。用户确认 Wi-Fi 自动连接，随后另行安装了[当前网络的外网设置](35-independent-wifi.md)。

**外屏恢复**　这次开机先黑屏，用户在“设置 → 显示器”切到镜像，再切回扩展后恢复。内核记录显示开机时曾切到 4K 30 Hz，约 58 秒已经切到 1080p 120 Hz，之后经过 1080p 60 Hz 再回 120 Hz。桌面总尺寸依次为 4080×1440、1920×1080、4080×2160。现在外屏在右，内屏相对下移 720 像素。驱动报告显示器能力扩展信息解析失败，链路协商成功。输出模式相同仍可能黑屏，不能断定是刷新率、坐标或解析警告单独引起。下次先验证新布局能否直接点亮。暂不自动切模式，不覆盖桌面配置。

## 日常使用

- 蓝牙从“设置 → 蓝牙”配对。实测 Ubuntu 能扫描，用户确认设备已连接。下次开机约 50 秒后才尝试接入，已经有控制器时跳过，不循环重试。没有验证蓝牙耳机音质或重启自动回连。
- 用户确认内置扬声器有声，单独重启 PulseAudio 并启动正式功放服务后又确认一次。登录时从 25% 音量开始，功放初始化后若超过 40% 则降至 40%，之后用户自行调整。用户随后确认麦克风和耳机可用，未区分接口、输入源或蓝牙音频，未另采集录音。内核仍报声音处理器固件没有加载，不能据此声称音效和保护算法完整可用。
- **当前屏幕**　内屏在左，2160×1440、60 Hz。机身 HDMI 外屏在右，1920×1080、120 Hz。用户确认扩展有画面，系统读回与之相符。1080p 镜像和双 1080p 60 Hz 上下扩展也都能用。若设置后黑屏，先等 GNOME 倒计时还原。可在桌面终端运行 `~/bin/kdual` 请求双 1080p 60 Hz、外屏在上，画面正常时点“保留更改”。快捷命令不在登录时运行。此前左右扩展在部分组合下黑屏，不应把屏幕方向或单一刷新率断言为原因。4K 能读出模式但未成功显示。当前桌面合成区域最大 4096×2160，内屏原生分辨率加 4K 横向超宽。
- U 盘换口后由 USB 3 接口识别，内核报告连接速率 5 Gbps。初次手动挂载后完成 16 MiB 读写核验。[后续桌面挂载和安全弹出](39-independent-usb.md)已实测。首次插入的接口、网口转接器和 Type-C 扩展坞另测。
- 指纹暂时仍须使用密码。没有录入、读取、复制或删除任何个人指纹。

## 部署边界和实现

[源文件目录](../trial/independent/)仅提供配置与启动逻辑，不能独立完成安装。驱动必须从用户本机匹配版本的 UOS 获取，禁止发到公开仓库。此次在原厂分区只读、未挂载的情况下，核对分区和程序后抽取指定文件。没有修改 UOS、内核、启动附件、无线和关机脚本。

1. 蓝牙使用本机原厂 `/usr/bin/hciattach`，独立放入 `/usr/local/lib/kirin/hciattach-hisi`，Ubuntu 自带程序原样保留。实机单次执行后程序正常退出，控制器仍在。系统级 `kirin-bluetooth.timer` 延时触发同名 service。安装时只启用定时器，实测现有控制器会跳过再次接入。BlueZ 已报告不支持一项广告监控复位，常规扫描、设备连接成功。
2. 当前账户 `~/.config/pulse/default.pa` 引用原虚拟声卡配置并尝试加载声卡及蓝牙模块。使用声卡 0、48 kHz 双声道 16 位、每段 960 帧和两段缓冲。实测只传配置目录时会误识别为耳机。原厂 `pulse-huawei-6-channels.conf` 及配套的四个输入输出路径文件放在 `/usr/local/lib/kirin/sound-v1`，路径文件还需出现在系统的 `/usr/share/pulseaudio/alsa-mixer/paths`。均为新增文件。
3. 两份原厂 hwaudioservice 长度相同但内容不同。实际生效的是 UOS `/usr/share/hw-audio/hwaudioservice`，在私有目录命名为 `hwaudioservice-alt`。配套库为 libtinyxml2.so.9、libaudio_utils.so、libdsp_interface.so、libc_secshared.so、liblog.so、libproperty.so。使用原厂 config.xml 和 sws_config.xml。双功放需要原机 `/odm/etc/audio/nxp` 下的 TAURUS 场景、TAURUS 双 tfa9874 算法和 tfa9874_tfa9874_configs.xml。确认真实加载这三份。已核对并增加设备树指定的 HiFi 固件文件，内核仍提示未加载，不手动写芯片寄存器。目录中另有对照用的旧程序和两份未选用的同机配置。
4. `kirin-speakers.path` 等待用户声音服务接口，单次服务运行 `/usr/local/lib/kirin/amp.py`。它只为本次功放进程准备临时设备入口、机器信息表和隔离的配置目录。原有设备文件的权限不变。临时服务以普通用户运行，不授予额外 Linux 权限，退出超时 4 秒，无自动重启。原始临时入口在进程启动后清理。实机读回和 systemd 配置检查通过。此版只适配当前 Independent 的 ubuntu 账户和硬件。
5. 指纹服务的 [GetDevices](https://fprint.freedesktop.org/fprintd-dev/Manager.html) 仍返回空。只读分析发现原厂 `com.huawei.Fingerprint` 和 Ubuntu 使用的 `net.reactivated.Fprint` 是不同服务。原厂需要 libhwFingerprint、libfingerprint、libteec、teecd 和 OpenSSL 1.1。隔离的动态链接器只列依赖，两个程序均无缺项，临时文件已清理。未运行厂商认证程序。teecd 涉及安全存储，[同系列设备的社区记录](https://github.com/kegechen/kirin9006c-deepin25/blob/13c095ae029579667886589b15b499b1f16a857e/docs/known-issues.md)明确提示共用存储时重新录入会影响另一边。下次在 UOS 只读核对实际服务和接口，再评估厂商支持的用户隔离和密码回退，不复制安全存储或替换登录模块。

## 回退与复核

未实测整机回退。先核对[文件摘要](../evidence/partition-devices.json)。若蓝牙影响无线，执行 `sudo systemctl disable --now kirin-bluetooth.timer` 阻止下次自动启动，不在远程连接中强制重置芯片。若声音异常，先退出播放和录音应用，停止监听及功放，再把本轮新增的用户音频配置改名保留，恢复系统原有虚拟输出。遇到自定义内容或已有同名备份先停下。

```sh
sudo systemctl disable --now kirin-speakers.path
sudo systemctl stop kirin-speakers.service
# 仅当该临时服务仍在运行时执行
sudo systemctl stop kirin-amp.service
mv -n ~/.config/pulse/default.pa ~/.config/pulse/default.pa.kirin-disabled
systemctl --user restart pulseaudio.service
```

下一次由用户安排正常电源操作后，复测 Wi-Fi 自动连接、kssh、蓝牙、扬声器、屏幕布局、文件、内存和退出时长。若出现卡顿，请保持接电，记录最后一行。不要为验证重新分区、重跑安装或重复加载原厂无线。
