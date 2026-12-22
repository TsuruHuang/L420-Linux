"""Use an already boot-tested synthetic workstation. No physical disks."""
from lab import station_check as st
from trial.reserve_build import overlay
from scripts.collect import digest

INJECT = b"""
        assert b'linux,dummy-virt' in Path('/proc/device-tree/compatible').read_bytes()
        assert self.data==Path('/dev/vda5')
        command('tune2fs','-m','1',str(self.data))
###CLOSE###
            assert b'linux,dummy-virt' in Path('/proc/device-tree/compatible').read_bytes()
            assert json.loads(Path('/etc/kirin/home.json').read_text())['disk']=='vda'
            import hashlib
            original = IMAGE.read_bytes()
            start = original.find(bytes(1048576))
            assert start >= 0
            offset = (start+4095)//4096*4096
            command('fallocate','-p','-o',str(offset),'-l','589824',str(IMAGE))
            assert IMAGE.lstat().st_blocks*512 < len(original)
            assert IMAGE.read_bytes()==original
            print('LAB-RESERVATION-GAP',flush=True)
"""


def verify(folder):
    proof=st.json.loads((st.CACHE/'proof.json').read_text())
    st.build.check(folder.resolve().parent==st.build.CACHE.resolve() and folder.name.startswith('station-')
                   and digest((folder/'packages.gz').read_bytes())==proof['packages'],'synthetic fixture')
    result={}
    for case in ('write','read'):
        def patch(original):
            result[case]=digest(overlay(original))
            return overlay(original,INJECT if case=='write' else b'')
        data=st.boot(folder,case,st.desktop(case),overlay=patch)
        log=(folder/(case+'.log')).read_bytes()
        st.build.check(data==proof[case] and b'Check reservation' not in log,'reservation failure')
        if case=='write':
            st.build.check(b'LAB-RESERVATION-GAP' in log and b'Reservation restored.' in log,'not exercised')
    st.build.check(result['write']==result['read'],'hook changed')
    (st.CACHE/'reserve-tested.txt').write_text(result['read'])
