"""Stream to an exclusive, sparse tmpfs file. Never trust allocated extent size."""
import os


def copy_extents(src,dst,size):
    if os.fstat(dst).st_size or os.fstat(src).st_size!=size or not size:
        raise ValueError('unexpected file size')
    os.ftruncate(dst,size)
    step=64*1024
    chunk=1024*1024
    empty=bytes(chunk)
    blank=bytes(step)
    pos=0
    while pos<size:
        buf=os.pread(src,min(chunk,size-pos),pos)
        if not buf:
            raise OSError('short read')
        if buf!=empty:
            for off in range(0,len(buf),step):
                part=buf[off:off+step]
                if part!=blank and os.pwrite(dst,part,pos+off)!=len(part):
                    raise OSError('short write')
            if os.pread(dst,len(buf),pos)!=buf:
                raise OSError('RAM mismatch')
        pos+=len(buf)
        if pos%(4*1024**3)==0:
            print('RAM copy',pos//1024**3,'of',size//1024**3,'GiB',flush=True)
    os.fsync(dst)
