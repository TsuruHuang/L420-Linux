# Independent · 自动校时、Firefox 和离线应用更新

> 历史研发记录。旧编号、设备状态和操作授权仅适用于当时的测试。请从[安装说明](../INSTALL.md)或[开发指南](../DEVELOPMENT.md)开始，勿照搬旧版写盘或恢复命令。

2026-12-19 UTC，Ubuntu 22.04 ARM64 独立版。用户选择保留 Windows 中转。L420 可以浏览网页，软件包由 Windows 下载和验签，再通过本次核对过指纹的 SSH 送入 Ubuntu。未启用 Snap、自动升级或新的在线软件源。

**直接重启验收。** 第 43 秒配置外网，第 46 秒自动纠正约 8 小时偏差，第 70 秒复测偏差约 0.23 秒。硬件时钟仍与 UTC 相差 8 小时。Firefox 版本保留。在当时的测试网络下，Codex 调用 rg 读回随机值通过。关机后冷启动另测。

## 日常使用

- 从应用列表打开 Firefox。默认浏览器、网页链接和 HTML 文件都指向 firefox.desktop。实测 Firefox 162.0.1 普通窗口可显示 Ubuntu 官网。已有窗口时，在桌面会话执行 `gio open https://example.com/`，确认 Firefox 显示 Example Domain。此前临时服务调用时没有持续窗口，未复核关闭所有窗口后的首次链接启动。
- 浏览器已补齐视频和音频解码库。安装前已开的窗口若无法播放，请保存标签页后完全退出 Firefox 再打开，无需重启电脑。
- 联网后校准 Ubuntu 的系统时钟。看时间用 `date`。校时诊断用 `python3 -ISB /usr/local/lib/kirin/clock_sync.py --check`。内置自动校时开关仍关闭，本机由独立服务处理。
- [校时程序](../trial/independent/clock_sync.py)使用当前受管 Wi-Fi 的联网标记。联网标记变化、开机约 65 秒及之后每 30 分钟检查。仅读取百度和 Ubuntu 官网的 HTTPS 响应时间，两者相差超过 4 秒就跳过。仅校正 3 秒以上且不超过 5 分钟的偏差，另允许本机实测的快 8 小时上下 5 分钟。断网或验证失败时不改。未写共用硬件时钟。实测从快约 28800 秒恢复至误差 1 秒以内，硬件时钟仍快 8 小时。下次启动联网后再复核。
- 校时服务和两个触发器位于 [independent](../trial/independent/)。要停用后续校时，可在 L420 执行 `sudo systemctl disable --now kirin-clock.path kirin-clock.timer`。不会回拨已经校准的时间。

## 下次在 Windows 更新应用

先在 Independent 终端运行 `kssh` 并保持打开。Windows 在项目根目录执行下列 PowerShell 命令。先与 L420 显示的完整指纹逐字核对，不一致时停止。只有安装阶段在本地隐藏提示中输入 Ubuntu 密码。

```powershell
python -m scripts.gnome_client identify
$pin = Read-Host '输入刚核对过的完整 SHA256 指纹'
python -m scripts.gnome_client offline-check --fingerprint $pin --packages firefox curl
python -m scripts.gnome_client offline-plan --fingerprint $pin --packages firefox curl
python -m scripts.gnome_client offline-install --fingerprint $pin --packages firefox curl
```

- check 比较版本，plan 下载、校验并在实机模拟，install 再核对和执行。版本相同时跳过。每次按当时的已签名索引重新计算，若版本与计划不符，在密码提示处取消再检查。可选 firefox、curl、firefox-media，其他候选组见 [GROUPS](../scripts/offline_apps.py)。未覆盖任意软件和自动补全依赖。
- Windows 依据 [Mozilla 的安装说明](https://support.mozilla.org/en-US/kb/manually-install-firefox-linux)核对发布密钥指纹，分别验证 Mozilla 和 Ubuntu 的 InRelease 签名、索引及包摘要。缓存与旧模拟快照分开。L420 [安装程序](../trial/independent/offline_install.py)复核独立分区、受保护分区和包信息。安装仅用传入的本地包，拒绝降级、删除和计划外变动。不要直接执行全系统升级。途中断线先运行 `dpkg --audit` 核对状态。
- 本轮新增 Firefox 162.0.1~build1，更新 curl、libcurl4、libcurl3-gnutls，从 7.81.0-1ubuntu1.30 到 7.81.0-1ubuntu1.32。安装前后包集合比对、依赖检查、dpkg 审计和更新后校时通过。没有修改内核、原厂无线、启动附件、UOS 或电源流程。
- 实机 `/var/backups/kirin-before-offline-v1` 保留包清单、dpkg 状态、软件源和时区文件，不能替代整机备份。Windows 私有缓存保留已验证的三个旧版 curl 包。回退时先关闭浏览器，模拟移除 firefox，保留个人配置。若确需撤回 curl 变更，先按旧签名索引核对三个包，模拟同批回退，避免只换其中一个库。未实测回退，禁止直接覆盖 dpkg 状态文件。

## Firefox 媒体复测

最初单独读取红色视频帧出现 `NotSupportedError`，AAC 音频出现 `EncodingError`。选择独立的 `firefox-media` 组，Windows 验证 Ubuntu 索引和包摘要后离线传入。实机模拟与安装一致，新增 19 个库，合计 37928 KiB，已有包未升级或移除。软件包审计通过。相同素材复测两项通过。若将来撤回，按安装前后差异模拟删除这些新增包，确认没有其他应用依赖再决定，勿批量自动清理。

复测可在 Windows 准备好 FFmpeg 后运行 `python -m scripts.gnome_client firefox-media --fingerprint $pin`。此处 firefox-media 是测试命令。仅在 offline 系列命令的 `--packages` 后面使用同名参数时才选择软件组。

[Windows 生成素材](../scripts/firefox_probe.py)，[实机测试程序](../probes/firefox_media.py)以普通用户启动无界面的临时 Firefox，只在本机回环地址提供测试网页。新版测试检查一秒带 AAC 音轨的 H.264 视频从红色变为蓝色并播放到结束，另测 AAC 解码后波形。两项均通过。测试静音，不涵盖扬声器、受版权保护的流媒体、高清视频性能或硬件加速。

## Independent 的 Codex 会话

基础安装不含 Codex。已单独安装的用户可在终端运行 `codex --version` 检查本地启动是否正常。在线使用还需要自行配置网络和登录账号。
