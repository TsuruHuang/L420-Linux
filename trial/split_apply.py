"""One enrolled maintenance session only. Never replay an interrupted installation."""
blocks=510740398080//B
logpath=work/'install.log'


def step(name):
    global phase
    phase=name
    print('KIRIN',name,flush=True)


def table():
    with open(diskname,'rb',buffering=0) as dev:
        head=dev.read(6*B)
        dev.seek(-5*B,2)
        return head+dev.read(5*B)


def compare_tables(before, after, expected, guid):
    check(geometry(after,blocks)==expected and after[B+56:B+72]==before[B+56:B+72], 'changed GPT')
    old=bytearray(before[B*2:B*6])
    struct.pack_into('<Q',old,4*128+40,expected[7][0]//8-1)
    name='KirinUbuntu'.encode('utf-16-le')
    start,size=expected[7]
    ENTRY.pack_into(old,7*128,LINUX,uuid.UUID(guid).bytes_le,start//8,(start+size)//8-1,0,name)
    check(old==after[B*2:B*6],'protected GPT entries')


def nodes():
    return [disk,*sorted(disk.glob('sdd[0-9]*'))]


def ro(node):
    return (node/'ro').read_text().strip()=='1'


def idle(parts):
    check(any(f.read_text().strip()=='1' for f in Path('/sys/class/power_supply').glob('*/online')),
          'AC power')
    check(len(Path('/proc/swaps').read_text().splitlines())==1 and
          Path('/sys/power/resume').read_text().strip()=='0:0','swap')
    check(int((disk/'size').read_text())*512==blocks*B and
          int((disk/'queue/logical_block_size').read_text())==B,'disk size')
    devices=nodes()
    check(len(devices)==len(parts)+1,'kernel partition count')
    numbers=set()
    for i,node in enumerate(devices):
        check(ro(node) and not any((node/'holders').iterdir()), 'unprotected or busy')
        if i:
            check(node.name=='sdd'+str(i) and [int((node/key).read_text()) for key in ('start','size')]
                  ==parts[i-1],'kernel geometry')
        number=(node/'dev').read_text().strip()
        dev=Path('/dev')/node.name
        st=dev.lstat()
        check(stat.S_ISBLK(st.st_mode) and number==f'{os.major(st.st_rdev)}:{os.minor(st.st_rdev)}','device')
        numbers.add(number)
    for path in Path('/proc').glob('[0-9]*/mountinfo'):
        try:
            lines=path.read_text().splitlines()
        except (FileNotFoundError,ProcessLookupError):
            continue
        check(not any(line.split()[2] in numbers for line in lines),'mounted partition')
    check(not any(Path('/sys/fs/ext4').glob('sdd*')),'ext4 in use')
    with open(diskname+'7','rb',buffering=0) as dev:
        buf=dev.read(4096)
    check(buf[-10:]==b'SWAPSPACE2' and str(uuid.UUID(bytes=buf[1036:1052]))==info['swap_id'],'swap changed')


@contextlib.contextmanager
def write_access(slot,parts):
    check(slot in (0,2,5,8) and slot<=len(parts),'write scope')
    call('udevadm','settle','--timeout=30')
    idle(parts)
    try:
        target=diskname+(str(slot) if slot else '')
        call('blockdev','--setrw',target)
        if not slot:
            for node in nodes()[1:]:
                if not ro(node):
                    call('blockdev','--setro','/dev/'+node.name)
        check([n.name for n in nodes() if not ro(n)]==[Path(target).name],'write scope changed')
        yield
    finally:
        os.sync()
        protect()


def publish(path,raw,prior=None):
    fd,tmp=tempfile.mkstemp(prefix='.kirin-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as f:
            os.fchmod(f.fileno(),0o600)
            check(f.write(raw)==len(raw),'short boot write')
            f.flush()
            os.fsync(f.fileno())
        check(Path(tmp).read_bytes()==raw,'temporary boot bytes')
        if prior is None:
            check(path.parent==boot and path.name in addons,'addon target')
            os.link(tmp,path)
        else:
            grub_check(raw)
            check(path==menu and filehash(menu)==prior,'unexpected menu')
            os.replace(tmp,menu)
            tmp=None
        check(path.read_bytes()==raw,'menu readback')
    finally:
        if tmp:
            os.unlink(tmp)
        handle=os.open(path.parent,os.O_DIRECTORY|os.O_RDONLY)
        try:
            os.fsync(handle)
        finally:
            os.close(handle)


def check_boot(which):
    call('e2fsck','-fn',diskname+'2',limit=600)
    with mounted(diskname+'2',boot):
        verify_original()
        check(menu.read_bytes()==assets[which] and not menu.is_symlink(),'menu')
        grub_check(menu.read_bytes())
        for name,raw in addons.items():
            check(filehash(boot/name)==hashlib.sha256(raw).hexdigest(),'addon bytes')


def install_menu(which):
    first=which=='interim'
    prior=info['before'] if first else hashlib.sha256(assets['interim']).hexdigest()
    with write_access(2,info['old' if first else 'new']):
        with mounted(diskname+'2',boot,write=True):
            verify_original()
            check(filehash(menu)==prior,'menu changed')
            for name,raw in addons.items():
                if first:
                    publish(boot/name,raw)
                check(filehash(boot/name)==hashlib.sha256(raw).hexdigest(),'addon changed')
            publish(menu,assets[which],prior)
    check_boot(which)


def filesystem(device,length,identity):
    with open(device,'rb',buffering=0) as f:
        sb=f.read(4096)[1024:2048]
    def word(offset):
        return struct.unpack_from('<I',sb,offset)[0]
    check(sb[56:60]==b'\x53\xef\x01\x00' and word(24)==2 and word(4)*8==length and
          word(336)==word(232)==word(404)==0 and not word(96)&4 and
          str(uuid.UUID(bytes=sb[104:120]))==identity,'filesystem geometry or health')
    call('e2fsck','-fn',str(device),limit=1800)


def clone_root():
    total=info['new'][7][1]*512
    check(stage.stat().st_size==total==96<<30 and stage.stat().st_ino==info['stage_inode'] and
          not call('losetup','-j',str(stage)),'root stage changed')
    # Compare every byte including unallocated space. Avoid rewriting equal flash ranges.
    size=4<<20
    for write in (True,False):
        step('copy dedicated root' if write else 'verify dedicated root')
        with (write_access(8,info['new']) if write else contextlib.nullcontext()):
            fd=os.open(newdev,(os.O_RDWR|os.O_EXCL if write else os.O_RDONLY)|os.O_NOFOLLOW)
            try:
                check(os.lseek(fd,0,2)==total,'destination size')
                with stage.open('rb',buffering=0) as src:
                    for pos in range(0,total,size):
                        raw=src.read(size)
                        on_disk=os.pread(fd,size,pos)
                        check(len(raw)==len(on_disk)==size,'short read')
                        if on_disk!=raw:
                            check(write,'copy mismatch')
                            check(os.pwrite(fd,raw,pos)==size,'short write')
                        if (pos+size)%(8<<30)==0:
                            print('KIRIN GiB',(pos+size)>>30,flush=True)
                if write:
                    os.fsync(fd)
            finally:
                os.close(fd)
        if write:
            call('blockdev','--flushbufs',str(newdev))
        idle(info['new'])
    filesystem(newdev,info['new'][7][1],info['volume'])
    with mounted(newdev,work/'target') as root:
        check((root/'etc/kirin/partition-v1').read_bytes()==b'jammy-independent-1\n' and
              (root/'home/ubuntu').stat().st_uid==1000 and (root/'usr/lib/systemd/systemd').is_file() and
              (root/'usr/local/lib/kirin-codex/bin/codex').is_file() and
              not (root/'usr/local/bin/kmaint').exists(),'installed system')


def migrate(script):
    old,new=info['old'],info['new']
    before=table()
    check(hashlib.sha256(before).hexdigest()==sys.argv[1] and plan(before,blocks,old)==new,'GPT preimage')
    step('recheck offline filesystems')
    idle(old)
    call('e2fsck','-fn',diskname+'2',limit=600)
    filesystem(data,old[4][1],info['data_id'])
    step('install recovery entry')
    install_menu('interim')
    offline()
    step('shrink offline Data')
    with write_access(5,old):
        call('e2fsck','-fp',str(data),limit=1800)
        call('resize2fs',str(data),str(new[4][1]//8),limit=7200)
    step('verify shrunk Data before GPT')
    idle(old)
    filesystem(data,new[4][1],info['data_id'])
    check_data()
    check(table()==before and request(call('sfdisk','--dump',diskname).decode(),diskname,
                                      old,new,info['guid'])==script,'table changed')
    step('create slot eight')
    with write_access(0,old):
        check(table()==before,'preimage changed')
        call(*flags(diskname,False),stdin=script,limit=300)
        call('udevadm','settle','--timeout=30')
    step('verify new GPT and Data')
    idle(new)
    compare_tables(before,table(),new,info['guid'])
    filesystem(data,new[4][1],info['data_id'])
    check_data()
    clone_root()
    compare_tables(before,table(),new,info['guid'])
    step('activate independent root and fallbacks')
    install_menu('final')
    compare_tables(before,table(),new,info['guid'])
    idle(new)
    step('Installation verified')


def launch():
    setup()
    script=prepare()
    # The worker owns the private mounts and survives a disconnected Wi-Fi session.
    fd=os.open(logpath,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    pid=os.fork()
    if not pid:
        os.setsid()
        os.dup2(os.open(os.devnull,os.O_RDONLY),0)
        os.dup2(fd,1)
        os.dup2(os.open(os.devnull,os.O_WRONLY),2)
        os.closerange(3,65536)
        try:
            migrate(script)
        except BaseException as exc:
            report_failure(exc)
            os._exit(1)
        os._exit(0)
    os.close(fd)
    with logpath.open('rb') as log:
        while True:
            finished,status=os.waitpid(pid,os.WNOHANG)
            sys.stdout.buffer.write(log.read())
            if finished:
                check(status==0,'worker stopped')
                return
            time.sleep(1)


if __name__=='__main__':
    try:
        launch()
    except BaseException as exc:
        report_failure(exc)
        raise SystemExit(1)
