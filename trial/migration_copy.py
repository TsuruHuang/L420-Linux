"""Bounded copy primitives. No device discovery, opening, activation or formatting."""
import hashlib
import struct


def insist(condition, why):
    if not condition:
        raise ValueError(why)


def swapped_header(page, original, target):
    # Sizes in bytes. Preserve the complete inactive v1 header except last_page.
    insist(4096 <= target < original and original % 4096 == target % 4096 == 0, 'swap size')
    insist(len(page) == 4096 and page[-10:] == b'SWAPSPACE2' and any(page[1036:1052])
           and struct.unpack_from('<III',page,1024) == (1,original//4096-1,0),'swap not idle or wrong size')
    return page[:1028] + struct.pack('<I',target//4096-1) + page[1032:]


def moves(old,new):
    """Return a dependency-checked list of (slot, byte source, destination, count)."""
    insist(len(old)==len(new)==8 and old[:3]==new[:3],'protected prefix')
    for layout in (old,new):
        pos = layout[0][0]
        for i in (1,2,3,4,5,8,6,7):
            start,size = layout[i-1]
            insist(start==pos and size>0 and start%2048==size%2048==0,'boundaries')
            pos += size
    insist(sum(old[6])==sum(new[6]) and old[3][0]==new[3][0] and new[4][1]>old[4][1]
           and all(new[i][1]<=old[i][1] for i in (3,5,6,7)),'wrong tail')
    # Slots 4, 6, and 8 have already been shrunk, 5 still has the original filesystem size.
    source = {i:(old[i-1][0]*512,min(new[i-1][1],old[i-1][1])*512) for i in (4,5,6,8)}
    result = []
    for i in (6,8,5):
        a,width = source.pop(i)
        b = new[i-1][0]*512
        if a==b:
            continue
        insist((i==5 and b<a) or (i in (6,8) and b>=a+width),'unexpected direction or overlap')
        insist(all(b+width<=p or p+w<=b for p,w in source.values()),'source in use')
        result.append((i,a,b,width))
    return result


def transfer(read,write,barrier,job,progress,chunk=8<<20,group=256<<20):
    """Verify each batch before subsequent batches can touch its input. No replay."""
    slot,a,b,width = job
    insist(slot in (5,6,8) and min(a,b,width,chunk,group)>0 and group%chunk==0 and
           all(n%4096==0 for n in (a,b,width,chunk,group)),'alignment')
    insist((slot==5 and b<a and a-b>=group) or (slot in (6,8) and b>=a+width),'unsafe copy')
    entire = hashlib.sha256()
    for start in range(0,width,group):
        stop = min(width,start+group)
        batch = hashlib.sha256()
        for off in range(start,stop,chunk):
            n = min(stop-off,chunk)
            buf = read(a+off,n)
            insist(len(buf)==n,'short source')
            batch.update(buf)
            entire.update(buf)
            if read(b+off,n)!=buf:
                insist(write(b+off,buf)==n,'short target')
        barrier()
        check = hashlib.sha256()
        for off in range(start,stop,chunk):
            n = min(stop-off,chunk)
            data = read(b+off,n)
            insist(len(data)==n,'short verify')
            check.update(data)
        insist(check.digest()==batch.digest(),'batch mismatch')
        progress(slot,stop,width)
    return entire.hexdigest()
