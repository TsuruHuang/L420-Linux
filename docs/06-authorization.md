# 06 · L420D 的 UOS 授权与管理员权限

> 历史研发记录。安装前先看[适用条件](../INSTALL.md#适用条件)。本页不要求更改 UOS 授权、固件设置或安全策略。

## 如何确认权限

兼容性初筛使用普通用户即可，见[安装说明](../INSTALL.md)。后续检查原厂启动文件和安装需要目标设备的管理员权限。系统授权状态、开发者模式和当前账户能否执行管理员操作应分别核对。

- 普通用户无法读取启动目录时，应记录为权限不足。不能据此断定文件不存在。
- 当状态服务没有运行或查询失败时，记录为未知。不要将一次缺失的返回值解释为授权到期。
- 仅在有权管理的设备上按官方流程核对权限。不要通过第三方激活脚本获取权限，不要在聊天、工单或仓库中公开口令、序列号、授权码或完整查询结果。

## 复核依据

[可选的只读探针](../probes/authorization.sh)与[结果解析](../scripts/inspect_run.py)用于区分权限状态。公开记录仅保留[初查](../evidence/authorization.json)与[复查](../evidence/activated.json)所需的技术信息。实机复查的启动文件范围见[原厂开机文件核查](07-boot.md)。

如需要确认随设备提供的授权，由持有人参照[华为 UOS 开发者模式说明](https://consumer.huawei.com/cn/support/content/zh-cn15962550/)和[华为授权查询指引](https://consumer.huawei.com/cn/support/content/zh-cn16043449/)处理。无法确认时请联系设备管理员或[统信技术支持](https://www.uniontech.com/Contact.html)。
