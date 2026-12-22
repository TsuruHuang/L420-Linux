"""双击启动 Windows 到 L420 Ubuntu 的普通用户终端。"""
import ipaddress
import subprocess
from . import network_client as client


def open_terminal():
    last = client.DIR/'last-ubuntu.txt'
    previous = None
    print('L420 Ubuntu 远程终端。连接已开机并联网的 System、Workspace 或 Network。')
    print('远程输入 exit 只断开 Windows 窗口。在 L420 本地输入 exit 会重启。', flush=True)
    if last.is_file():
        previous = str(ipaddress.IPv4Address(last.read_text(encoding='ascii').strip()))
        if (client.DIR/('host-'+previous)).is_file():
            print('正在核对上次连接的 Ubuntu 身份。', flush=True)
            rc = client.main([previous,'shell'])
            if rc != 255:
                return rc
            print('上次的连接已不可用。如果 L420 没有重新开机，请先检查网络。')
    print('System 保存软件和个人文件。Workspace 只保存个人文件。Network 只用内存。')
    print('按回车进入终端后，输入 wifi 连接无线。')
    print('用 cat /run/kirin-wlan0.txt 查看 SSH 地址和本次身份指纹。')
    if previous:
        print(f'地址还是 {previous} 时，输入 y 复用地址。新开机仍需核对身份。')
    value = input('输入地址或直接回车退出 ').strip()
    if not value:
        return 0
    addr = previous if previous and value.lower()=='y' else str(ipaddress.IPv4Address(value))
    print('下方会读出指纹，和 L420 屏幕核对即可。无需抄写或输入密码。',flush=True)
    if client.main([addr,'pair']):
        return 1
    return client.main([addr,'shell'])


if __name__=='__main__':
    try:
        result = open_terminal()
    except (KeyboardInterrupt,EOFError):
        result = 0
    except (OSError,ValueError,subprocess.SubprocessError):
        print('没有建立连接。请检查地址、设备身份和网络。')
        result = 1
    raise SystemExit(result)
