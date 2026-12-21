"""Generate an sfdisk script only from the matching enrolled GPT. Units here are logical sectors."""
import re
import uuid


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def request(dump, disk, old, new, guid):
    require(len(old)==7 and len(new)==8 and old[:4]+old[5:]==new[:4]+new[5:7], 'protected geometry')
    start,length=old[4]
    require(new[4][0]==start and new[4][1]+new[7][1]==length and
            new[7][0]==start+new[4][1] and new[7][1]>0 and new[4][1]>2*new[7][1]
            and start+length==old[5][0] and all(v%2048==0 for pair in (new[4],new[7]) for v in pair),
            'split geometry')
    require(re.fullmatch('/dev/[vs]d[a-z]',disk) and str(uuid.UUID(guid))==guid, 'disk and slot')
    lines=dump.splitlines()
    require(lines.count('label: gpt')==1 and lines.count('sector-size: 4096')==1 and
            lines.count('device: '+disk)==1 and lines.count('unit: sectors')==1, 'not enrolled 4Kn')
    indices=[i for i,s in enumerate(lines) if s.startswith('/dev/')]
    require(len(indices)==7, 'not seven partitions')
    for n,i in enumerate(indices,1):
        match = re.fullmatch(re.escape(disk+str(n))+r'\s*:\s*start=\s*(\d+), size=\s*(\d+), type=(.+)',lines[i])
        require(match and [int(match[1])*8,int(match[2])*8]==old[n-1], 'existing partition')
        if n==5:
            lines[i]=lines[i][:match.start(2)]+str(new[4][1]//8)+lines[i][match.end(2):]
    lines.append(f'{disk}8 : start={new[7][0]//8}, size={new[7][1]//8}, '
                 f'type=0FC63DAF-8483-4772-8E79-3D69D8477DE4, uuid={guid}, name="KirinUbuntu"')
    return ('\n'.join(lines)+'\n').encode()


def flags(disk, preview):
    return ['sfdisk','--lock=nonblock','--wipe','never','--wipe-partitions','never',
            *(['--no-act'] if preview else []),disk]
