"""Maintainer entry. Windows x64, CPython 3.12 with Tk, otherwise only the standard library."""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile
import venv

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',required=True,help='release media folder or HTTPS base URL')
    parser.add_argument('--wheels',type=Path,help='optional offline Windows x64 wheel directory')
    parser.add_argument('--output',type=Path,default=ROOT/'references/portable')
    args=parser.parse_args()
    if sys.platform!='win32' or sys.version_info[:2]!=(3,12) or sys.maxsize<2**32:
        parser.error('Use CPython 3.12 x64 on Windows')
    import tkinter
    if not tkinter.TclVersion:
        parser.error('Tk required')
    ref=ROOT/'references'
    ref.mkdir(exist_ok=True)
    dest=args.output.absolute()
    if (ref.resolve()!=ref or dest.resolve()!=dest or not dest.is_relative_to(ref)
            or (dest.exists() and any(dest.iterdir()))):
        parser.error('Choose a fresh output directory under references')
    source=args.source if args.source.startswith('https://') else str(Path(args.source).absolute())
    with tempfile.TemporaryDirectory(dir=ref,prefix='portable-build-') as tmp:
        python=Path(tmp)/'Scripts/python.exe'
        venv.create(tmp,with_pip=True)
        command=[python,'-I','-m','pip','install','--disable-pip-version-check','--no-cache-dir',
                 '--only-binary=:all:','--require-hashes','-r',ROOT/'scripts/factory-windows.txt']
        if args.wheels:
            command.extend(['--no-index','--find-links',args.wheels.absolute()])
        subprocess.run(command,cwd=ROOT,check=True)
        subprocess.run([python,'-B','-E','-s','-m','scripts.factory_portable',dest,'--source',source],
                       cwd=ROOT,check=True)


if __name__=='__main__':
    main()
