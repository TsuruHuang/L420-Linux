"""Run the L420 isolation experiment from Windows with python -m lab.run."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
import json
import re
import shutil

from . import build
from .build import CACHE, LAB, check
from .vm import (vm, create_disk, disk_hash, DATA_START, MIB, UBUNTU_START,
                 UBUNTU_SIZE, SWAP_START, SECTOR, fixture)

RESULTS = {
    'reference': 'reference-missing', 'observe': 'marker-read', 'missing': 'missing',
    'damaged': 'damaged', 'duplicate': 'ambiguous', 'dirty': 'dirty', 'full': 'ubuntu',
    'boot': 'ubuntu', 'reboot': 'ubuntu', 'generic': 'ubuntu', 'badflags': 'unsafe-options',
    'badconfig': 'resume-config', 'unguarded': 'no-resume-guard', 'repair': 'unsafe-options',
    'persistent': 'ubuntu', 'persistent-again': 'ubuntu',
}
MUTATIONS = {'damaged': 'corrupt', 'dirty': 'unclean', 'full': 'full'}
NOTES = sha256(b'fictional personal data, for testing only\n').hexdigest()


def traffic(trace, dedicated=False):
    """Total virtual-controller reads/writes, including pre-init, raw disk and shutdown I/O."""
    ranges = {'data': (DATA_START, DATA_START + 384*MIB), 'swap': (SWAP_START, UBUNTU_START)}
    if dedicated:
        ranges['ubuntu'] = (UBUNTU_START, UBUNTU_START + UBUNTU_SIZE)
    counts = {k + '_' + op: 0 for k in (*ranges, 'total') for op in ('read', 'write')}
    for row in trace.read_text('ascii').splitlines():
        match = re.fullmatch(r"virtio_blk_handle_(read|write) vdev \S+ req \S+ sector (\d+) nsectors (\d+)", row)
        check(match, 'unexpected QEMU trace format')
        op, first, n = match[1], int(match[2]), int(match[3])
        counts['total_' + op] += n
        for name, (start, end) in ranges.items():
            counts[name + '_' + op] += max(0, min(first+n, end//SECTOR) - max(first, start//SECTOR))
    check(counts['total_read'] > 0, 'no trace reads')
    return counts


def validate_io(case, counts):
    check(counts['swap_write'] == 0, case + ' swap write')
    check((counts['swap_read'] > 0) == (case == 'observe'), case + ' swap observation')
    if case.startswith('persistent'):
        check(counts['total_write'] == counts['ubuntu_write'] > 0, 'write outside Ubuntu')
        check(counts['data_read'] == 0, 'read of UOS data')
    elif case == 'reference':
        check(counts['total_write'] == counts['data_write'] > 0, 'no reference writes')
    else:
        check(counts['total_write'] == 0, 'unexpected virtual disk writes')


def fingerprint(path):
    # Split the disk also at the ends of both GPTs. Only p8 may change in dedicated tests.
    boundaries = [0, DATA_START, DATA_START + 384*MIB, SWAP_START, UBUNTU_START,
                  min(UBUNTU_START+UBUNTU_SIZE, path.stat().st_size-MIB), path.stat().st_size]
    hashes = {}
    whole = sha256()
    with path.open('rb') as disk:
        for key, a, b in zip(('front', 'data', 'recovery', 'swap', 'ubuntu', 'end'), boundaries, boundaries[1:]):
            part = sha256()
            for _ in range((b-a)//MIB):
                chunk = disk.read(MIB)
                check(len(chunk) == MIB, 'short disk')
                part.update(chunk)
                whole.update(chunk)
            hashes[key] = part.hexdigest()
        check(not disk.read(1), 'extra bytes')
    hashes['whole'] = whole.hexdigest()
    return hashes


def validate(case, fields, changed):
    def expect(**want):
        for key, value in want.items():
            check(fields.get(key) == value, f"{case}: {key} expected {value}, got {fields.get(key)}")
    expect(result=RESULTS[case], io7_written='0')
    check(fields['kernel'] == build.KERNELS['generic' if case == 'generic' else 'aws'], case)
    expect(resume_node='unavailable' if case == 'generic' else '0:0')
    if case == "observe":
        check(int(fields['io7_read']) > 0, 'swap read counter did not work')
    else:
        expect(io7_read='0')
    if case == 'reference':
        check(int(fields['io5_written']) > 0 and changed == ['data'], "no positive write control")
        expect(outer='rw', notes=NOTES)
    else:
        expect(io5_written='0')
        check(changed == (['ubuntu'] if case.startswith("persistent") else []), f"{case}: {changed}")
    if case in ('boot', 'reboot', 'generic', 'missing', 'damaged', 'full'):
        expect(notes=NOTES, outer='ro', protected='7')
    if case == 'full':
        expect(data_available_kib='0')
    if case == 'duplicate':
        expect(disks='2')
    if RESULTS[case] == 'ubuntu':
        expect(os='ubuntu', release='24.04', pid1='/usr/lib/systemd/systemd', arch='aarch64',
               version='255', handoff='systemd', swaps='0', host_visible='no', protected='7',
               resume=fields['resume_node'], scratch_write='ok',
               scratch_before='present' if case == 'persistent-again' else 'absent')
        if case.startswith("persistent"):
            expect(root='ext4', io5_read='0', remount='ro')
        else:
            expect(root='overlay', inner='ro')
    else:
        check("handoff" not in fields and "pid1" not in fields, 'unexpected handoff')


def run_suite():
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    folder = CACHE / ('run-' + stamp)
    folder.mkdir()
    print("Experiment:", folder, flush=True)
    records = {}
    baseline, direct = folder / 'base.raw', folder / 'dedicated.raw'

    def seed(disk, dedicated):
        create_disk(disk, dedicated)
        fields = vm(folder, disk, 'seed', 'seed-' + disk.stem)
        check(fields['result'] == ('partition-seeded' if dedicated else 'seeded'), fields)
        check(fields['notes'] == NOTES and fields['io7_written'] == '0', fields)
        return fields.get('image')

    def measure(case, disk, action, writable=True):
        fixture(disk, folder)
        before = fingerprint(disk)
        kind = 'generic' if case == 'generic' else 'aws'
        fields = vm(folder, disk, action, case, image, kind=kind, writable=writable)
        trace = folder / (case + '.trace')
        counts = traffic(trace, dedicated=action == 'dedicated')
        after = fingerprint(disk)
        changed = [k for k in before if k != 'whole' and before[k] != after[k]]
        record = {'case': case, 'qemu_read_only': not writable, 'guest': fields,
                  'trace_sha256': disk_hash(trace), 'log_sha256': disk_hash(folder / (case + '.log')),
                  'sectors': counts, 'changed': changed, 'before': before, 'after': after}
        if case in MUTATIONS:
            record['setup'] = MUTATIONS[case]
        if case == 'full':
            record['allocation_error'] = 'ENOSPC'
        (folder / (case+'.json')).write_text(json.dumps(record, indent=2), encoding='utf8')
        validate(case, fields, changed)
        validate_io(case, counts)
        records[case] = record

    def scenario(case):
        if case == 'persistent':
            measure(case, direct, 'dedicated')
            measure('persistent-again', direct, 'dedicated')
            return
        disk = folder / (case + '-test.raw')
        shutil.copyfile(baseline, disk)
        if case in MUTATIONS:
            mode = MUTATIONS[case]
            mutated = vm(folder, disk, mode, 'make-' + case)
            check(mutated['result'] == ('dirty-seeded' if case == 'dirty' else 'modified'), case)
            if case == 'full':
                check(mutated.get('allocation') == 'ENOSPC', "missing full-disk signal")
        action = 'boot' if case in (*MUTATIONS, 'generic') else case
        measure(case, disk, action, writable=case != 'generic')
        if case == 'boot':
            measure('reboot', disk, 'boot')
        if case == 'duplicate':
            check(disk_hash(folder/'duplicate.raw') == records[case]['before']['whole'], 'duplicate changed')
            (folder/'duplicate.raw').unlink()
        # Delete only the disposable copy created for this case. Keep reproducible base disks.
        disk.unlink()

    with ThreadPoolExecutor(3) as pool:
        img = pool.submit(seed, baseline, False)
        part = pool.submit(seed, direct, True)
        image = img.result()
        check(re.fullmatch('[a-f0-9]{64}', image), 'no image digest')
        part.result()
        jobs = [c for c in RESULTS if c not in ("reboot", "persistent-again")]
        list(pool.map(scenario, jobs))
    check(set(records) == set(RESULTS), 'missing test')
    report = {'start_utc': stamp, 'end_utc': datetime.now(timezone.utc).isoformat(),
              'arm64_qemu_only': True, 'passed': len(records), 'image_sha256': image,
              'inputs_sha256': disk_hash(CACHE / 'inputs.json'),
              'payloads': {p: disk_hash(CACHE / p) for p in ('root.tar', 'aws.kernel', 'generic.kernel',
                           'aws.cpio', 'generic.cpio', 'conflict.cpio')},
              'sources': {p.name: disk_hash(p) for p in sorted(LAB.glob('*')) if p.suffix in ('.sh', '.py')},
              'cases': [records[c] for c in RESULTS]}
    (folder / 'report.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf8', newline='\n')
    shutil.copyfile(CACHE / 'inputs.json', folder / 'inputs.json')
    print(f"PASS: {len(records)} cases. {folder / 'report.json'}")
    return folder


if __name__ == "__main__":
    build.build()
    run_suite()
