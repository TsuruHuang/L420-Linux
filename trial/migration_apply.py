"""One-shot offline migration. Appended only after the controller verifies the full archive."""
import signal
import traceback


def protect():
    for _ in range(4):
        _run('udevadm','settle','--timeout=30')
        _run('blockdev','--setro',disk_name)
        nodes=sorted(disk_node.glob('sdd[0-9]*'))
        for entry in nodes:
            if (entry/'ro').read_text().strip()!='1':
                _run('blockdev','--setro','/dev/'+entry.name)
        time.sleep(.5)
        if len(nodes)==8 and nodes==sorted(disk_node.glob('sdd[0-9]*')) and all(
                (entry/'ro').read_text().strip()=='1' for entry in [disk_node,*nodes]):
            return
    raise ValueError('block flags')


@contextlib.contextmanager
def access(n,layout):
    ensure((layout==old and n in (0,2,4,6,8)) or (layout==new and n in (2,5,8)),'write scope')
    _run('udevadm','settle','--timeout=30')
    detached(layout)
    device=disk_name+(str(n) if n else '')
    try:
        _run('blockdev','--setrw',device)
        nodes=[disk_node,*sorted(disk_node.glob('sdd[0-9]*'))]
        if not n:
            for entry in nodes[1:]:
                if (entry/'ro').read_text().strip()!='1':
                    _run('blockdev','--setro','/dev/'+entry.name)
        ensure(len(nodes)==9 and [e.name for e in nodes if (e/'ro').read_text().strip()!='1']
               ==[Path(device).name],'write protection scope')
        yield device
    finally:
        os.sync()
        protect()


def publish(path,before,after):
    ensure(path.resolve()==path and path.parent.stat().st_uid==0 and not path.parent.stat().st_mode&0o022,
           'publish path')
    if before is not None:
        st=path.lstat()
        ensure(stat.S_ISREG(st.st_mode) and st.st_uid==0 and st.st_nlink==1
               and not st.st_mode&0o022 and path.read_bytes()==before,'previous file')
    fd,tmp=tempfile.mkstemp(prefix='.migrate-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as out:
            os.fchmod(out.fileno(),0o600 if before is None else stat.S_IMODE(st.st_mode))
            ensure(out.write(after)==len(after),'write file')
            out.flush()
            os.fsync(out.fileno())
        ensure(Path(tmp).read_bytes()==after,'temporary bytes')
        if before is None:
            os.link(tmp,path)
            os.unlink(tmp)
        else:
            ensure(path.read_bytes()==before,'prior digest')
            os.replace(tmp,path)
        tmp=None
        d=os.open(path.parent,os.O_DIRECTORY|os.O_RDONLY)
        try:
            os.fsync(d)
        finally:
            os.close(d)
        ensure(path.read_bytes()==after,'readback')
    finally:
        if tmp:os.unlink(tmp)


def menu_change(layout,before,after):
    verify_boot(before)
    with access(2,layout):
        with mounted(2,True) as boot:
            if before=='before':
                for name,data in assets.items():
                    if not name.endswith('.gz'):continue
                    ensure(re.fullmatch(r'kirin-(?:recovery|(?:partition|daily8|station8|check8)-r1)\.gz',name),
                           'boot whitelist')
                    path=boot/name
                    if not os.path.lexists(path):
                        publish(path,None,data)
                    ensure(file_hash(path)==data_hash(data),'layer')
            publish(boot/'grub/custom.cfg',assets[before],assets[after])
    detached(layout)
    fs_check(2,layout[1][1]//8)
    verify_boot(after)


def change_size(n,layout):
    ensure((n==5 and layout==new) or (n in (4,6,8) and layout==old),'resize order')
    before=old[n-1][1]//8
    count=new[n-1][1]//8
    note('resize offline volume '+str(n))
    fs_check(n,before)
    with access(n,layout) as dev:
        _run('e2fsck','-fp',dev,timeout=3600)
        _run('resize2fs',dev,str(count),timeout=10800)
        _run('tune2fs','-r',str(count*(1 if n==5 else 5)//100),dev)
    detached(layout)
    fs_check(n,count)
    reserve_check(n)


def reserve_check(n):
    with open(disk_name+str(n),'rb',buffering=0) as f:
        page=f.read(4096)
    count=new[n-1][1]//8
    ensure(struct.unpack_from('<I',page,1032)[0]==count*(1 if n==5 else 5)//100,'reserved blocks')


def between_verified_batches(n,done,total):
    power()
    if not done%(4<<30) or done==total:
        note('copied and compared slot %d MiB %d of %d'%(n,done>>20,total>>20))


def new_header():
    return swapped_header(assets['swap'],old[6][1]*512,new[6][1]*512)


def relocate():
    jobs=moves(old,new)
    ensure([j[0] for j in jobs]==[6,8,5],'dependency order')
    # Stash the inactive swap header before slot 6 reaches its former position.
    replacement=new_header()
    target=assets['target']
    prior=table_bytes()
    ensure(data_hash(prior)==expected['table'] and prior[:4096]==target[:4096],'preimage')
    for n in (4,5,6,8):
        _run('blockdev','--flushbufs',disk_name+str(n),timeout=300)
    with access(0,old) as dev:
        fd=os.open(dev,os.O_RDWR|os.O_EXCL|os.O_NOFOLLOW)
        try:
            end=os.lseek(fd,0,os.SEEK_END)
            ensure(end==510740398080,'raw size')

            def read(pos,count):
                return os.pread(fd,count,pos)

            def barrier():
                os.fsync(fd)
                os.posix_fadvise(fd,0,0,os.POSIX_FADV_DONTNEED)

            def table():
                return read(0,6*4096)+read(end-5*4096,5*4096)

            ensure(table()==prior and read(old[6][0]*512,4096)==assets['swap'],'source changed')
            barrier()
            for job in jobs:
                n,a,b,width=job
                power()
                ensure(b>=new[4][0]*512 and b+width<=new[6][0]*512,'destination bounds')
                _ext4(read(a,4096),ids[str(n)],width//512)
                note('move volume '+str(n))

                def writer(pos,data):
                    ensure(b<=pos and pos+len(data)<=b+width,'outside destination')
                    return os.pwrite(fd,data,pos)

                transfer(read,writer,barrier,job,between_verified_batches)
                _ext4(read(b,4096),ids[str(n)],width//512)
            note('preserve swap identity at the new size')
            swap_position=new[6][0]*512
            ensure(os.pwrite(fd,replacement,swap_position)==4096,'swap write')
            barrier()
            ensure(read(swap_position,4096)==replacement and table()==prior,'table changed')
            power()
            # Write backup entries then header, then primary entries then header.
            note('publish verified partition boundaries')
            for off,data in ((end-5*4096,target[6*4096:10*4096]),(end-4096,target[10*4096:]),
                             (2*4096,target[2*4096:6*4096]),(4096,target[4096:2*4096])):
                ensure(os.pwrite(fd,data,off)==len(data),'GPT write')
                os.fsync(fd)
                ensure(read(off,len(data))==data,'GPT readback')
            barrier()
            ensure(table()==target,'GPT complete')
        finally:
            os.close(fd)
        _run('blockdev','--rereadpt',disk_name,timeout=120)
        _run('udevadm','settle','--timeout=30')
    detached(new)
    _run('sfdisk','--verify',disk_name)
    with open('/dev/sdd7','rb',buffering=0) as src:
        ensure(src.read(4096)==replacement,'new swap device')
    ensure(_run('blkid','-p','-s','UUID','-o','value','/dev/sdd7').decode().strip()==old_shared['swap'],
           'swap lookup')
    for n in (4,5,6,8):
        fs_check(n,min(old[n-1][1],new[n-1][1])//8)
    detached(new)


def migrate():
    note('install temporary RAM-only rescue entry')
    menu_change(old,'before','interim')
    for n in (4,6,8):
        change_size(n,old)
    note('verify factory files after offline shrink')
    verify_payload()
    independent(old_shared)
    detached(old)
    relocate()
    note('verify relocated Data before expansion')
    retained()
    change_size(5,new)
    note('update Shared enrollment')
    independent(old_shared)
    with access(8,new):
        with mounted(8,True) as root:
            p=root/'etc/kirin/shared.json'
            before=p.read_bytes()
            ensure(json.loads(before)==old_shared,'shared enrollment changed')
            publish(p,before,json.dumps(new_shared,sort_keys=True).encode())
    detached(new)
    note('verify roles and retained files')
    for n in (2,3,4,5,6,8):
        fs_check(n,new[n-1][1]//8)
        if n in (4,5,6,8):reserve_check(n)
    verify_payload()
    retained()
    independent(new_shared)
    detached(new)
    note('activate new Ubuntu layout')
    menu_change(new,'interim','final')
    detached(new)
    note('migration verified')


def launch():
    global work
    power()
    detached(old)
    work=Path('/run/kirin-migrate-once')
    work.mkdir(mode=0o700)
    ensure(work.resolve()==work and work.stat().st_uid==0 and stat.S_IMODE(work.stat().st_mode)==0o700
           and _run('findmnt','-nro','FSTYPE','-T',str(work)).strip()==b'tmpfs','private work')
    log=work/'progress'
    fd=os.open(log,os.O_WRONLY|os.O_EXCL|os.O_CREAT|os.O_NOFOLLOW,0o600)
    pid=os.fork()
    if not pid:
        os.setsid()
        signal.signal(signal.SIGHUP,signal.SIG_IGN)
        os.dup2(os.open(os.devnull,os.O_RDONLY),0)
        os.dup2(fd,1)
        os.dup2(os.open(os.devnull,os.O_WRONLY),2)
        os.closerange(3,65536)
        try:
            migrate()
        except BaseException as err:
            print('KIRIN stopped',current,type(err).__name__,
                  [s.lineno for s in traceback.extract_tb(err.__traceback__)][-6:],flush=True)
            os._exit(1)
        os._exit(0)
    os.close(fd)
    with log.open('rb') as f:
        while True:
            done,status=os.waitpid(pid,os.WNOHANG)
            sys.stdout.buffer.write(f.read())
            sys.stdout.buffer.flush()
            if done:
                ensure(status==0,'worker stopped, no replay')
                return
            time.sleep(1)
