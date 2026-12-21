"""Called only in the matched temporary RAM desktop after controller checks."""
import shutil
import stat
import tempfile
import signal
import ctypes
import time

blocks=info['size']//B
diskname='/dev/sdd'
work=Path('/run/kirin-factory-work')
source=work/'source'
target=work/'ubuntu'
kit=base/'factory22'
image=base/'preview-ram/image'


def rehearse():
    # An isolated scratch overlay catches package/configuration errors before any disk writes.
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        upper=Path(tmp)/'upper'
        scratch=Path(tmp)/'scratch'
        upper.mkdir()
        scratch.mkdir()
        options=f'lowerdir={source},upperdir={upper},workdir={scratch}'
        with mounted_at(target,'-t','overlay','-o',options,'overlay'):
            configure('install')
            configure('verify')
    media_check()


def session():
    os.environ.clear()
    os.environ.update(PATH='/usr/sbin:/usr/bin:/sbin:/bin',LC_ALL='C',HOME='/root')
    os.umask(0o022)
    offline()
    check(time.time()>1577836800,'check system clock')
    check(sys.argv[1]==info['table'] and call('findmnt','-nro','FSTYPE','-M','/').strip()==b'overlay'
          and call('findmnt','-nro','FSTYPE','-M','/run').strip()==b'tmpfs','maintenance only')
    check(any(int(p.read_text())>=65 for p in Path('/sys/class/power_supply').glob('*/capacity')),
          'battery low or missing')
    check(ctypes.CDLL(None).unshare(0x20000)==0,'mount namespace')
    call('mount','--make-rprivate','/')
    idle(info['old'])
    check(image.resolve()==image and image.is_file() and image.stat().st_size==info['bytes']
          and call('sha256sum',str(image)).split()[0].decode()==info['sha256'],'media digest')
    check(call('findmnt','-nro','FSTYPE','-T',str(image)).strip()==b'tmpfs','source not in memory')
    job=sys.stdin.buffer.readline(100).strip()
    work.mkdir(mode=0o700,exist_ok=True)
    for folder in (source,target):
        folder.mkdir(exist_ok=True)
        check(not any(folder.iterdir()),'busy')
    with mounted_at(source,'-t','squashfs','-o','loop,ro,nodev,nosuid',str(image)):
        media_check()
        if job==b'preview':
            for name in ('e2image','e2fsck','resize2fs','sfdisk','wipefs','zstd','mke2fs'):
                check(shutil.which(name),name)
            rehearse()
            filesystem(data,info['old'][4][1],info['data_id'])
            script=request(call('sfdisk','--dump',diskname).decode(),diskname,
                           info['old'],info['new'],info['guid'])
            try:
                call(*flags(diskname,True),stdin=script)
            finally:
                protect()
            offline()
            idle(info['old'])
            print('KIRIN-PREVIEW',Path('/proc/sys/kernel/random/boot_id').read_text().strip())
            return
        check(job==b'install '+Path('/proc/sys/kernel/random/boot_id').read_bytes().strip(),'boot changed')
        (work/'started').touch(exist_ok=False)
        for sig in (signal.SIGHUP,signal.SIGINT,signal.SIGTERM):
            signal.signal(sig,signal.SIG_IGN)
        # Continue locally if the management connection drops after the final confirmation.
        with (work/'install.log').open('xb') as log:
            saved=os.dup(1)
            try:
                os.dup2(log.fileno(),1)
                os.dup2(log.fileno(),2)
                populate()
                os.sync()
            finally:
                os.dup2(saved,1)
                os.close(saved)
        print('KIRIN offline verification complete',flush=True)


if __name__=='__main__':
    session()
