"""Read only local backup progress without requesting credentials or opening an SSH session."""
import subprocess

from scripts.migration_backup import ROOT, ORDER, metadata


def report():
    query = ("@(Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
             "Where-Object { $_.CommandLine -match 'scripts\\.gnome_client migration-backup\\b' }).Count")
    count = subprocess.check_output(['powershell.exe','-NoProfile','-Command',query],text=True).strip()
    print('Backup processes:',count)
    for f in sorted(ROOT.glob('before-*'), key=lambda p:p.stat().st_ctime):
        if not f.is_dir() or f.is_symlink() or f.resolve()!=f:
            continue
        print('Received MiB by slot (last chunk may be incomplete):',
              {n:sum(p.stat().st_size for p in f.glob(f'{n}-*.dpapi'))>>20 for n in ORDER})
        print('Streams received:',[n for n in ORDER if (f/f'completed-{n}.dpapi').is_file()])
        if (f/'verified.dpapi').is_file():
            metadata(f)
            print('Full verification recorded, archive manifest validated.')
        else:
            print('Full verification NOT recorded.')
        print('Migration start flag:',(f/'started.dpapi').exists(),
              'finish flag:',(f/'finished.dpapi').exists())


if __name__=='__main__':
    report()
