import gzip
import json
import struct
import subprocess
import unittest
from unittest.mock import patch

from scripts import boot_archive, inspect_boot as boot


def record(name, data, nlink=1):
    name = name.encode() + b'\0'
    fields = (1, 0o100755, 0, 0, nlink, 0, len(data), 0, 0, 0, 0, len(name), 0)
    hdr = b'070701' + b''.join(b'%08x' % n for n in fields) + name
    return hdr + b'\0' * (-len(hdr) % 4) + data + b'\0' * (-len(data) % 4)


TRAILER = record('TRAILER!!!', b'')


class AuditTests(unittest.TestCase):
    def test_hardlinked_applets(self):
        data = record('usr/bin/mount', b'', 2) + record('usr/bin/busybox', b'ELF', 2) + TRAILER
        result = boot_archive.inspect_initrd(data)
        self.assertEqual(result['tools']['usr/bin/mount'], 'executable')
        self.assertEqual(result['tool_aliases']['usr/bin/mount'], 'busybox')

    def test_prefixed_arguments_and_private_values(self):
        args = ['root=UUID=private', 'ro']
        cmd = ['reboot_reason=private', 'BOOT_IMAGE=' + boot.KERNEL[5:]] + args
        result = boot.arg_diff(args, cmd)
        self.assertTrue(result['matches_after_boot_image'])
        self.assertEqual(result['running_only'], ['reboot_reason'])
        self.assertFalse(boot.arg_diff(args, cmd + ['unknown=private'])['matches_after_boot_image'])
        self.assertNotIn('private', json.dumps(result))

    def test_kernel_gzip_and_pe_table(self):
        raw = bytearray(512)
        raw[0:2] = b'MZ'
        raw[56:60] = b'ARM\x64'
        struct.pack_into('<I', raw, 60, 128)
        raw[128:134] = b'PE\0\0\x64\xaa'
        raw[152:154] = b'\x0b\x02'
        struct.pack_into('<II', raw, 128 + 168, 400, 24)
        result = boot.kernel_info(gzip.compress(raw))
        self.assertTrue(result['arm64_magic'])
        self.assertTrue(result['pe']['has_certificate_table'])
        struct.pack_into('<II', raw, 128 + 168, 500, 24)
        self.assertFalse(boot.pe_info(raw)['has_certificate_table'])
        with self.assertRaises(ValueError):
            boot.kernel_info(gzip.compress(raw)[:-4])

    def test_resume_label_and_graphics_comparison(self):
        raw = record('conf/conf.d/resume', b'RESUME=UUID=sensitive') + TRAILER
        result = boot_archive.inspect_initrd(raw, {'sensitive': 'SWAP'})
        self.assertEqual(result['resume_targets'], ['SWAP'])
        self.assertNotIn('sensitive', json.dumps(result))
        args = ['root=UUID=private', 'DEEPIN_GFXMODE=$resolution']
        cmd = ['BOOT_IMAGE=' + boot.KERNEL[5:], args[0], 'DEEPIN_GFXMODE=auto']
        diff = boot.arg_diff(args, cmd)
        self.assertFalse(diff['matches_after_boot_image'])
        self.assertTrue(diff['matches_after_boot_image_except_gfxmode'])
        self.assertFalse(boot.arg_diff(args, cmd + ['rw'])['matches_after_boot_image_except_gfxmode'])

    def test_mixed_archive_never_expands_to_disk(self):
        early = record('firmware', b'non-public') + TRAILER
        main = (record('init', b'#loop=*)\nloop=*)\n') + record('sbin/losetup', b'ELF') +
                record('scripts/local', b'roflag=-w\nloopdev=$(losetup -f)\n') +
                record('conf/conf.d/resume', b'RESUME=UUID=sensitive\n') + TRAILER)
        result = boot_archive.inspect_initrd(early + b'\0' * 16 + gzip.compress(main))
        self.assertEqual(result['formats'], ['newc', 'gzip', 'newc'])
        self.assertEqual(result['scripts']['init']['lines']['loop'], [2])
        self.assertEqual(result['scripts']['scripts/local']['lines']['loop_find'], [2])
        self.assertEqual(result['tools']['sbin/losetup'], 'executable')
        self.assertTrue(result['resume_configured'])
        self.assertNotRegex(json.dumps(result), 'sensitive|non-public')

    def test_legacy_lz4(self):
        try:
            import lz4.block
        except ImportError:
            self.skipTest("lz4 unavailable")
        raw = record('init', b'run-init') + TRAILER
        block = lz4.block.compress(raw, store_size=False)
        data = b'\x02\x21\x4c\x18' + struct.pack('<I', len(block)) + block
        self.assertEqual(boot_archive.members(data)[1]['init'][1], b'run-init')
        with self.assertRaises(ValueError):
            boot_archive.members(data[:-2])

    def test_invalid_cpio(self):
        for data in (b'070701', record('../bad', b'data') + TRAILER,
                     record('init', b'abc')[:-2], b'not compressed', TRAILER):
            with self.subTest(data=data[:12]), self.assertRaises(ValueError):
                boot_archive.members(data)

    def test_grub_summary_drops_credentials_and_ids(self):
        kernel = boot.KERNEL[5:]
        args = 'root=UUID=secret ro resume=/dev/sdd7'
        cfg = (f'password_pbkdf2 name hidden\nmenuentry "private label" {{\n'
               f'linux {kernel} {args}\ninitrd {boot.INITRD[5:]}\n}}\n')
        files = {boot.MENU: cfg.encode(), boot.ENV: b'next_entry=\nsaved_entry=private\n',
                 boot.STUB: b'search.fs_uuid idsecret root\n'}
        out = boot.inspect_grub(files, f'BOOT_IMAGE={kernel} {args}'.encode(),
                                {'secret': 'Roota', 'idsecret': 'Boot'})
        self.assertTrue(out['linux'][0]['matches_cmdline_excluding_boot_image'])
        self.assertEqual(out['linux'][0]['volume'], 'Roota')
        self.assertTrue(out['initrd'][0]['paired_filename'])
        self.assertEqual(out['lines']['password_directive'], [1])
        self.assertTrue(out['grubenv_nonempty']['saved_entry'])
        self.assertFalse(out['grubenv_nonempty']['next_entry'])
        self.assertNotRegex(json.dumps(out), 'private|secret|hidden')

    def test_fixed_paths_and_hashes(self):
        data = {path: path.encode() for path in boot.FILES}
        stats = b''.join(b'81a4 %d\n' % len(blob) for blob in data.values())
        hashes = b''.join((boot.collect.digest(blob) + '  ' + path + '\n').encode()
                          for path, blob in data.items())
        stream = b''.join(data.values())
        for mode in ('ok', 'banner', 'wrong_hash', 'symlink', 'short'):
            calls = []
            def run(cmd):
                calls.append(cmd)
                self.assertTrue(cmd.startswith(boot.SUDO + '-- '))
                self.assertTrue(cmd.endswith(' -- ' + ' '.join(boot.FILES)))
                if '/stat ' in cmd:
                    if mode == 'banner':
                        return b'notice\n' + stats + b'complete\n'
                    return stats.replace(b'81a4', b'a1ff') if mode == 'symlink' else stats
                if '/sha256sum ' in cmd:
                    if mode == 'banner':
                        return hashes + b'session closed\n'
                    return hashes
                self.assertIn('/bin/cat ', cmd)
                if mode == 'banner':
                    return b'notice\n' + stream + b'complete\n'
                return {'short': stream[:-1], 'wrong_hash': stream[:-1] + b'!'}.get(mode, stream)
            with self.subTest(mode=mode):
                if mode in ('ok', 'banner'):
                    self.assertEqual(boot.read_checked(run), data)
                else:
                    with self.assertRaises(ValueError):
                        boot.read_checked(run)
                    if mode == 'symlink':
                        self.assertEqual(len(calls), 1)

    def test_password_not_in_arguments(self):
        calls = []
        def fake(args, **kwargs):
            self.assertNotIn('example-password', ' '.join(args))
            self.assertIn('StrictHostKeyChecking=yes', args)
            calls.append(kwargs['input'])
            return subprocess.CompletedProcess(args, 0, b'ok', b'')
        with patch.object(boot.collect, 'program', return_value='ssh'), \
             patch.object(boot.subprocess, 'run', side_effect=fake):
            run = boot.command_runner('test@host', 'example-password')
            run(boot.SUDO + '-l')
            run('uname -r')
        self.assertEqual(calls, [b'example-password\n', b''])

    def test_kernel_change_stops_inspection(self):
        cmds = []
        def run(cmd):
            cmds.append(cmd)
            return b'other release'
        with self.assertRaises(SystemExit):
            boot.audit(run)
        self.assertEqual(cmds, [boot.SUDO + '-l', 'uname -r'])
