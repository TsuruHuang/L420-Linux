# L420D · Ubuntu 22.04 Independent 的 GPU 验证路线

> 历史研发记录。旧编号、设备状态和操作授权仅适用于当时的测试。请从[安装说明](../INSTALL.md)或[开发指南](../DEVELOPMENT.md)开始，勿照搬旧版写盘或恢复命令。

**Independent 实机已验证普通用户可以调用 Mali 计算及离屏绘图。** 桌面继续使用 CPU 软件绘图。下一步验证独立窗口的画面传递，尚未测量浏览器性能、功耗或整机桌面加速。

## 2026-12-19 UTC 实机结果

1. 首次将五个已核验的库放进个人目录下的临时目录，加载检查超时，停止后续测试，确认临时目录已清除。没有证据确定内核具体在哪一步等待。
2. 同一组库改放到 `/usr/local/lib` 下仅本次使用的隔离目录，由管理员准备和清理。实际加载、计算与绘图在普通用户进程中完成。计算和显示环境互相隔离，未改 Mesa、桌面设置或设备权限。
3. 五个库映射和所需入口均正确。OpenCL 识别到 Mali，1024 字节填充与读回一致。GBM 使用渲染设备，EGL 1.4 识别到 Mali，16×16 离屏缓冲区先红后青，中心像素读回正确。退出后核对无残留目录，图形会话和无线仍正常。不能由此推断桌面或其他应用已启用硬件加速。
4. 实机 22.04 自带 Wayland 客户端动态符号表有 `wl_proxy_marshal_flags`，未见 `wl_proxy_ref`、`wl_proxy_unref`、`wl_proxy_get_refcount`。后续优先用两个进程分别绘图和显示。

## 已知事实

| 来源 | 结果 | 能得出的结论 |
| --- | --- | --- |
| [本机原厂硬件记录](01-target.md) | Mali-G78，22 核，原厂 Valhall r23p0，配套用户库为 `libmali.so.0.23.0` | 有明确匹配的原厂驱动组合 |
| [早期 GNOME RAM 实机](21-gui-trials.md) | OpenCL 计算 800×450 像素，通过内存复制在软件桌面显示。默认 EGL 图形环境初始化报 `0x3001`。Vulkan 创建设备报 `-4`，发现访问渲染节点被拒 | 可做 GPU 计算，不能据此推断桌面在用 GPU |
| [24.04 自管 GNOME 实机](22-workstation.md)，代码 `ad7d8bd`、`370afd3` | 普通用户可用渲染节点后，Vulkan 图形队列创建成功。通过 GBM 显式选择渲染设备，EGL 1.4 离屏红、青两色读回正确，重启后复测通过。默认 EGL 仍失败，GTK 窗口未成功 | 离屏绘制有可复现的先例。GTK 窗口和整套桌面仍是后续阶段 |
| Independent 重启后普通用户只读复核，2026-12-19 UTC | `/dev/mali0`、`/dev/dri/renderD128`、`/dev/dri/card0` 的读写权限检查均通过。原厂显示接口为 hisidrmfb。X11 提供 DRI2 和 Present，未列出 DRI3 | 不需照搬旧版临时改属主的程序。权限检查未验证实际打开、分配缓冲区和提交绘图 |
| 同一 Independent 会话 | `/etc/environment` 和 GNOME Shell 均有 `LIBGL_ALWAYS_SOFTWARE=1`、`GALLIUM_DRIVER=llvmpipe`、`LP_NUM_THREADS=3`。筛选的绘图库中只见 `libLLVM-15.so.1`。未发现旧测试目录 `~/kirin-mali`，系统 `libwayland-client0` 为 `1.20.0-1ubuntu0.1` | 与[保留软件绘图的配置](../trial/partition_repair.py)一致。没有直接取得桌面合成器的渲染器字符串，也没有在本轮只读复核中运行 GPU 程序 |

## 为什么优先做这条路线

- [Mesa 环境变量说明](https://docs.mesa3d.org/envvars.html)解释了强制软件绘图和选择 llvmpipe 的作用。去掉变量无法补齐厂商库、窗口接口与缓冲区交接。本轮保留桌面设置。
- [Linux 渲染节点说明](https://docs.kernel.org/gpu/drm-uapi.html#render-nodes)区分了绘图入口和显示控制入口。GBM 用来管理绘图缓冲区，EGL 用来建立绘图环境。第一轮只用渲染入口，不切换显示模式，不申请主显示控制权。
- [项目对照记录](02-comparison.md)确认厂商库需要三个 Wayland 私有接口。旧机测中原厂库缺 GTK 需要的 `wl_proxy_marshal_flags`，Ubuntu 库缺厂商需要的 `wl_proxy_unref`。X11 缺 DRI3 也是需核对的差异，尚未证明它是窗口失败的唯一原因。
- [Mesa Panfrost 支持表](https://docs.mesa3d.org/drivers/panfrost.html)所列 Valhall 型号未见 G78。仅凭架构同名无法认定本机适配。暂缓更换内核、套用 L410 驱动或移植面向其他桌面合成器的补丁。

## 下一轮可执行的验证

1. **准备隔离测试。** 旧 [Mali 探针](../probes/gnome_mali.py) 和 [Vulkan 探针](../probes/gnome_vk.py) 只接受旧版 RAM 或自管 GNOME。[GTK 探针](../probes/gnome_gtk.py)还限定旧显示号。已为 Independent 增加[单独入口](../probes/independent_mali.py)，保留旧检查。核对普通用户、`kirin_partition` 启动标记、独立版版本文件、根与个人目录均在独立 ext4 卷。
2. **在 Windows 核验本机原厂包。** 对照 [trial_bundle](../scripts/mali_collect.py) 的文件清单与摘要，检查 Mali、厂商基础库、Wayland 客户端和服务端、libffi 共五个文件。旧构建函数依赖此前的私有归档，不能作为公开分发包。若归档缺失或来源不符就暂停。检查 Jammy 和原厂库实际导出的符号。只传本机核验过的文件到私有临时目录，读回比对。仅对子进程设置库搜索路径，禁止写入系统库路径或桌面环境。
3. **先逐项测离屏。** 普通用户进程关闭内存转储，移除显示连接环境，每项单独限时。沿用旧探针的 15 秒上限，先确认加载路径及入口，再测 OpenCL 的 1024 字节读回、GBM + EGL 的 16×16 红青像素。必须同时确认渲染器包含 Mali、像素正确、没有图形错误。旧程序会捕获异常并打印 JSON，退出码为零仍需检查结果字段。Vulkan 队列另测，不作为 EGL 成功的前提。
4. **验证普通窗口。** 建议一个进程只用原厂库生成连续变化的测试帧，另一个只用 Ubuntu 自带图形库显示。用有界的共享内存传入已知格式的像素，逐帧核对颜色、帧序号、显示延迟和 CPU。这个实验可定位窗口兼容问题，但有复制成本。若进展顺利，再调查双方能否共享同一块图像缓冲区并同步读写。勿在同一进程全局混装两版 Wayland。
5. **最后评估实际收益。** 相同分辨率和刷新率下对照软件绘图，记录帧间隔、CPU、温度、内存、内外屏显示及异常日志。查看 [旧桌面负载记录](23-desktop-load.md)时注意窗口移动请求数并非实际显示帧率。Firefox 现有 [H.264 播放通过](38-independent-offline.md)只能证明能解码，硬件视频解码要另测。独立窗口通过后，先验证可退出的嵌套测试桌面，待独立版备份可恢复再评估默认登录桌面。

## 新探针的交付和判定

[本地单测](../tests/test_independent_mali.py)覆盖错误目标、用户身份、私有目录、文件摘要、缺失库、超时和错误像素。单测使用替身，实机测试另行进行。旧代码基线为 `816a14c`，探针同时固定旧函数文件的 LF 文本摘要和两份原厂库的摘要。修改旧函数时需重新审查。复测命令为 `python -m unittest discover -s tests -p test_independent_mali.py`。

通过已核对指纹的 SSH 调度，Windows 使用 `python -m scripts.gnome_client gpu-independent --fingerprint $pin`。[控制端](../scripts/independent_gpu.py)只接受本机此前核验过的私有库包。管理员口令仅在隐藏提示中输入。

- 目标须为 22.04 ARM64，原厂内核 `5.4.96-arm64-desktop`，实际测试用户 UID 1000。使用新建的 `/usr/local/lib/.kirin-gpu-<16个随机字符>` 及其 lib 子目录，属主为 root，组为 1000，目录 0750，文件 0640。传输后读回比对，拒绝符号链接、硬链接及额外库。只在本轮子进程使用，退出后清理。
- `lib` 只含 `libmali.so.0.23.0`、`libc_secshared.so`、`libwayland-client.so.0`、`libwayland-server.so.0` 和 `libffi.so.6`。标准输入是 Windows 从已核验归档生成的一个 JSON 对象，键为这五个文件的名字，值为相应的小写 SHA-256 十六进制摘要。发送后关闭输入。不能让设备根据待测文件自己生成预期摘要。无需传入密码或厂商原始日志。
- 每次使用 `/usr/bin/python3 -ISB <目录>/independent_mali.py <模式>`，不向外层进程注入加载器变量或桌面会话。由探针设置子进程私有库路径、临时用户目录与缓存，禁用内存转储。子进程重新核验并检查自己的五个库映射。仅探针内部使用 `--worker`。图形调用限时 15 秒，父进程等待子进程上限 22 秒。每次独立运行并检查退出状态及 JSON，遇到失败不要继续下一项。

| 模式 | 通过条件 | 未覆盖 |
| --- | --- | --- |
| `inspect` | `loaded` 和 `entrypoints` 均为真 | 库可加载不代表能提交工作 |
| `compute` | `loaded`、`mali`、`buffer` 均为真 | 只验证 1024 字节缓冲区的填充和读回 |
| `gbm` | `loaded`、`mali`、`gbm`、`pixels` 均为真，EGL 为 1.4 或 1.5 | 两个颜色的中心像素验证，未显示窗口或测帧率 |

每次核对输出的 `test` 与请求模式完全相同。程序拒绝驱动加载失败、非预期库映射、渲染节点不符、软件渲染回退或错误结果。没有增加窗口、Vulkan、OpenCL 绘图文件输出或后台驻留模式。若仅有 `driver load`，先在 Windows 对照动态库依赖和导出符号。若 `gbm` 初始化失败，先核对渲染设备与组件版本，不要强制加载到桌面。

## 停止和回退

文件核验不符、节点不可用、超时、图形设备丢失或像素不符，停止该轮并保留脱敏结果。若出现画面冻结、异常升温、内存耗尽或无线掉线，停止后续负载，不自动重试、注销或重启。只关闭本轮创建的进程，清理本轮临时文件，复核原桌面与无线。不得修改系统 Mesa、显示设备权限、GDM、Xorg、启动附件或 UOS。模拟可验证流程和错误处理，Mali 绘图与真实送屏仍须实机验收。
