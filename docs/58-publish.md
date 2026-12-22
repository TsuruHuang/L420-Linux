# 发布 L420 Setup v4.6.0-rc.2

> 历史研发记录。旧编号、设备状态和操作授权仅适用于当时的测试。请从[安装说明](../INSTALL.md)或[开发指南](../DEVELOPMENT.md)开始，勿照搬旧版写盘或恢复命令。

> 历史记录。当前候选为 `v4.6.1-rc.1`，请使用 [构建说明](../BUILD.md)。

这个版本建议作为 **Pre-release（预发布）** 提供给愿意备份和反馈的测试者。尚未上传 GitHub。发布目录为项目下的 `references/release-v4.6.0-rc.2`。

| 本地内容 | 去哪里 |
| --- | --- |
| repository | 单独建立的 Git 仓库，已准备 main 分支和 v4.6.0-rc.2 标签。只推送这个仓库。 |
| assets | 三个发布附件，直接拖入 GitHub Release。不要压成一个大包。 |
| github-release.md | 复制全文作为 Release 正文，包含两个 ZIP 的 SHA-256。 |

**不要在开发项目根目录执行 git push 或上传整个 references。** 主工程含历史和机器专用资料。不要把私有驱动补充包、备份、配对材料、终端日志加入发布仓库。

两个附件包都附带 AI-HELP.md、AI-REPORT.txt 和 TROUBLESHOOTING.md，已与发布仓库逐字节比对。已装好系统的用户只需下载约 17 KB 的 L420-Check。反馈时先看手册第 0 节，按模板给出已去除个人信息的现象，不上传完整日志。对于写盘结果不明确的反馈，先保留现场，见 S05。

本版沿用 rc.1 安装逻辑，保留它的源码提交、原目录和校验值。若已发布 rc.1，请用新目录下的 repository 连接原 GitHub 仓库，跳过创建仓库。保留旧发布页，给 rc.2 新建预发布。

## 1．建立 GitHub 仓库

登录 [GitHub 新建仓库](https://github.com/new)，名称可用 `L420-Setup`。可以先选 Private 预览，准备开放下载时再设为 Public。创建时保留空仓库，不勾选 README、.gitignore 或许可证模板。复制页面给出的 HTTPS 地址。

## 2．推送已准备好的源码

在文件管理器打开发布目录下的 **repository**，在地址栏输入 `powershell` 并回车。先逐行运行以下命令。

```powershell
git rev-parse --show-toplevel
git status --short
git log -1 --oneline
git tag --points-at HEAD
git remote -v
```

确认第一行的路径以 `release-v4.6.0-rc.2/repository` 结束。工作区应干净，提交开头为 `8166bb8`，标签为 `v4.6.0-rc.2`。第一次运行没有远程地址。此独立仓库只包含 115 个审核过的路径，作者标识使用通用的 L420 Setup 和保留的 .invalid 邮箱，无开发仓库历史。

把下面的 YOUR-NAME 和仓库名换成你刚复制的 GitHub 地址。首次运行可能需要在浏览器中登录 GitHub。

```powershell
git remote add origin https://github.com/YOUR-NAME/L420-Setup.git
git remote -v
git push -u origin main
git push origin v4.6.0-rc.2
```

如果 origin 已存在，先核实地址，正确就跳过第一行。如果提示远端已有不同历史，请停止检查，不要强制推送。[GitHub 官方推送指南](https://docs.github.com/en/migrations/importing-source-code/using-the-command-line-to-import-source-code/adding-locally-hosted-code-to-github)

## 3．建立预发布

1. 仓库首页打开 **Releases → Draft a new release**。在 **Choose a tag** 选择已推送的 `v4.6.0-rc.2`。
2. 标题建议填 `L420 Setup v4.6.0-rc.2 · Ubuntu 22.04 ARM64`。用记事本打开上一级的 `github-release.md`，复制内容到正文。
3. 将 **assets** 里的三个文件分别拖到附件区，等上传完成。完整安装包约 1.41 GiB，在 [GitHub Release 单个附件须小于 2 GiB 的限制](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases)以内。
4. 勾选 **This is a pre-release**。建议先 **Save draft**，核对标签、正文、附件和可见性。公开整包前自行确认镜像及所含组件的分发条件，参阅 [Canonical 的说明](https://canonical.com/legal/intellectual-property-policy)。
5. 核对后点击 **Publish release**。若仓库是私有的，只有获授权的用户可以下载。公开后分享版本页链接，提醒用户从 Assets 下载 Windows 完整包。[GitHub 官方 Release 指南](https://docs.github.com/en/repositories/releasing-projects-on-github/managing-releases-in-a-repository)

## 4．发布后验证

从版本页重新下载三个附件放到同一个空目录，终端进入该目录运行下面的命令。两行均应显示 OK。

```powershell
Get-Content -LiteralPath .\SHA256SUMS.txt | ForEach-Object {
    $expected, $file = $_ -split '  ', 2
    if ($file -notin @('L420-Check-v4.6.0-rc.2.zip','L420-Setup-v4.6.0-rc.2-win-x64.zip')) { throw '文件名异常' }
    if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $expected) { throw "校验失败 $file" }
    Write-Output "OK $file"
}
```

再对照本机原始摘要。完整解压并在另一台 Windows 上执行向导第一步，无需连接 L420。不要在已有第八分区的机器上重装。后续改动请使用新标签和新附件，保留旧版对应的源码和摘要。

## 本轮验证边界

- 开发工程 371 项测试，导出仓库 17 项测试。两者有重叠。独立构建后已在空目录解压并执行 Windows 自检。
- 沿用 rc.1 的测试结果。该轮使用现有加密备份的原厂材料，在内存中模拟两种驱动来源。相同输入下七包及四份启动文件一致。隔离 ARM64 模拟通过合并、缩容、安装、桌面缓存、只读复查和两轮账户检查。
- 实机从七分区到八分区的成功记录来自分阶段修订，见主项目 docs/57-return-seven.md。未在另一台机器用这个 ZIP 完整实装，未在本轮更改现有 L420。工具未签名。自检不会代替真人试听、外设连接或整盘还原演练。
- 本地完整包有 12 个文件，小型检查包有 5 个文件。原厂驱动由目标 UOS 提供。两个基础镜像检查了用户目录、密码记录、SSH 文件、机器身份等敏感路径。发行仓库不包含镜像或个人工作区，仍需维护者提供已校验的介质才能重建完整包。
