"""Windows portable controller. No shell, local SSH agent, per-user SSH config or stored passwords."""
from contextlib import contextmanager
import base64
import hashlib
import io
import re
import socket
import uuid

from scripts import factory_install as host, factory_media as media
from scripts.factory_prepare import check, pkg
from trial import factory_boot as boot


def local_check(folder, supplement=None, notify=lambda message:None):
    """No access to a machine, its enrollment, or old VM fixtures."""
    notify('正在校验 Ubuntu 22.04 桌面和启动文件')
    base,busy,rows=media.read(folder)
    notify('正在检查无线组件和七个适配包的安装模板')
    prep=host.prep
    cfg=dict(disk='sdd',parts=prep.kit.reference(),data=str(uuid.uuid4()),swap=str(uuid.uuid4()),
             volume=str(uuid.uuid4()),bytes=prep.kit.MEDIA[0],sha256=prep.kit.MEDIA[1],anchor=3)
    old=cfg['parts']
    start,size=old[4]
    space=48*1024**3//512
    new=old[:4]+[[start,size-space]]+old[5:]+[[start+size-space,space]]
    boot.maintenance(dict(cfg,recovery_parts=new))
    boot.independent(dict(cfg,parts=new,internet=True))
    prep.worker({})
    prep.driver_check()
    prep.enroll_code(packed=supplement is not None)
    host.backup.sender('0'*64)
    host.backup.sender('0'*64,measure=True)
    if supplement is not None:
        assets=prep.driver_bytes(supplement)
        for name in prep.vendor_radio.HISI:
            assets.pop(name)
        assets[pkg.LIB+'busybox']=busy
        _,plan=pkg.release(pkg.components(assets))
        check(plan['packages']==boot.net.records('kirin-packages.json')['package_sha256'],'package release mismatch')
    else:
        check(len(pkg.components())==6 and len(prep.requests())==30,'template inventory')
    return base,busy,rows


class Connection:
    def __init__(self,transport,secret,notify):
        self.transport=transport
        self.secret=secret
        self.notify=notify

    @contextmanager
    def request(self,command,body=b'',stream=None):
        with self.transport.open_session(timeout=20) as channel:
            channel.settimeout(3600)
            channel.exec_command(command)
            if command.startswith(host.inspect_boot.SUDO) or command.startswith('grep -qw kirin_data_check '):
                channel.sendall(self.secret.encode()+b'\n')
            if body:
                channel.sendall(body)
            if stream is not None:
                image,files=stream
                sent=0
                with image.open('rb') as src:
                    while block:=src.read(2<<20):
                        channel.sendall(block)
                        sent+=len(block)
                        if sent%(32<<20)==0:
                            self.notify(f'正在传送 Ubuntu 桌面   {sent*100//media.prep.kit.MEDIA[0]}%')
                for data in files.values():
                    channel.sendall(data)
            channel.shutdown_write()
            with channel.makefile('rb',1<<18) as response:
                yield response,channel.recv_exit_status

    def run(self,command,body=b'',stream=None):
        with self.request(command,body,stream) as (response,status):
            chunks=[]
            remaining=(321<<20)+1
            while chunk:=response.read(min(remaining,1<<20)):
                chunks.append(chunk)
                remaining-=len(chunk)
                check(remaining>0,'remote output too large')
            check(status()==0,'remote operation stopped')
            return b''.join(chunks)

    def submit(self,program,stream=None):
        return host.stock_reply(self.run(host.stock_loader(program),program,stream))

    def maintenance(self,remote,action):
        self.notify('正在内存里试装并核对磁盘' if action==b'preview' else '正在安装，请保持供电和连接')
        return self.run(remote,action+b'\n').strip()

    def backup(self,command,folder,table,*,parts):
        self.notify('正在备份 Data、启动分区和 EFI，完成后将逐块读回')
        with self.request(command) as (response,status):
            host.backup.store_stream(response,folder,table,status,self.notify,parts=parts)


@contextmanager
def connect(address,user,ask,notify,key=None):
    import paramiko
    address=host.private(address)
    port=22 if key is None else 2222
    check(re.fullmatch(r'[A-Za-z_][A-Za-z0-9_.-]{0,63}',user),'UOS username')
    with socket.create_connection((address,port),timeout=12) as sock, paramiko.Transport(sock) as transport:
        transport.get_security_options().key_types=('ssh-ed25519',)
        transport.start_client(timeout=18)
        server=transport.get_remote_server_key()
        pin='SHA256:'+base64.b64encode(hashlib.sha256(server.asbytes()).digest()).decode().rstrip('=')
        check(ask('UOS' if key is None else 'RAM',pin) is True,'unconfirmed SSH host')
        transport.set_keepalive(15)
        if key is not None:
            transport.auth_publickey(user,paramiko.Ed25519Key.from_private_key(io.StringIO(key.decode('ascii'))))
        secret=ask('PASSWORD','UOS' if key is None else 'RAM')
        check(secret and not any(c in secret for c in '\r\n\0'),'invalid input')
        if key is None:
            transport.auth_password(user,secret,fallback=False)
        check(transport.is_authenticated(),'authentication failed')
        yield Connection(transport,secret,notify)


def valid_folder(root,name):
    check(re.fullmatch('machine-[a-z0-9_]{8}',name),'enrollment name')
    folder=root/name
    check(folder.resolve()==folder and folder.is_dir() and not (folder/'started.dpapi').exists(),
          'already started or invalid enrollment')
    return folder


def perform(action,address,user,folder,root,pack,machine,ask,notify,*,internet=True,expected=None):
    check(action in ('local','inspect','stage','preview','install'),'action')
    def approve(step,detail=''):
        check(ask(step,detail) is True,'cancelled')
    if action in ('local','inspect','stage'):
        supplement=host.prep.load_pack(pack) if pack is not None else None
        inputs=local_check(folder,supplement,notify)
        if action=='local':
            return
    check(root.resolve()==root,'unsafe data path')
    root.mkdir(exist_ok=True)
    if action in ('inspect','stage'):
        if action=='stage':
            check(bool(expected),'inspection changed')
        notify('正在连接 UOS，请准备核对指纹')
        with connect(address,user,ask,notify) as link:
            notify('正在核对原厂机器、分区、启动文件和驱动')
            return host.enroll(link.run,link.submit,action,folder/media.JAMMY,inputs,supplement,root,root,approve,
                               internet=internet,expected=expected if action=='stage' else None)
    work=valid_folder(root,machine)
    record=host.check_stock(work)
    check(pkg.digest(host.prep.worker(record['info']))==record['worker'],'installer source changed')
    notify('已核对准备记录和原启动文件，正在连接本次 Install RAM')
    code=host.prep.staging_code(record)
    check(host.backup.unseal(work/'staged.dpapi')==pkg.digest(code).encode(),'stage mismatch')
    check((root/'client.dpapi').is_file(),'paired key missing')
    key,public=boot.net.identity(root)
    check(pkg.digest(public)==record['public'],'paired key changed')
    with connect(address,'ubuntu',ask,notify,key) as link:
        host.run_session(work,None,None,record,action=='install',connection=link,approve=approve)
