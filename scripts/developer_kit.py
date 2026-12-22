"""Build the installer from a clean export and locally verified input files only."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

from scripts import factory_media as media, factory_release as release

ROOT = release.ROOT
check = release.check


def destination(name):
    """Restrict outputs to a new, direct child of this checkout's private folder."""
    import re
    check(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,47}', name), 'invalid build name')
    folder = ROOT / 'references' / name
    check(folder.resolve() == folder and not folder.exists() and not folder.is_reserved(),
          'choose a new build name, no links')
    return folder


def read_kit(archive, folder, inventory):
    """Never extract or run the downloaded executable, even if present."""
    prefix = release.product.NAME + '/media/'
    with zipfile.ZipFile(archive) as z:
        items = [entry for entry in z.infolist() if entry.filename.startswith(prefix)]
        check(len(items) == len(inventory) and
              {entry.filename for entry in items} == {prefix + name for name in inventory},
              'missing, duplicate or unexpected media entries')
        for entry in items:
            name = entry.filename[len(prefix):]
            check(name == Path(name).name and '/' not in name and '\\' not in name and
                  ':' not in name and name not in ('', '.', '..'), 'invalid media name')
            spec = inventory[name]
            check(entry.file_size == spec[0], 'unexpected size for ' + name)
            path = folder / name
            with z.open(entry) as source, path.open('xb') as dest:
                shutil.copyfileobj(source, dest, 2 << 20)
            media.verify(path, spec)


def build(args):
    check(sys.platform == 'win32' and sys.version_info[:2] == (3, 12)
          and sys.maxsize > 2**32, 'use 64-bit Python 3.12 on Windows')
    out = destination(args.name)
    specs = media.inventory()
    check(json.loads((ROOT / 'MEDIA.json').read_bytes()) ==
          {name: list(spec) for name, spec in specs.items()}, 'media manifest mismatch')
    ref = out.parent
    ref.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ref, prefix='kit-work-') as tmp:
        job = Path(tmp)
        if args.kit:
            inputs = job / 'media'
            inputs.mkdir()
            read_kit(args.kit, inputs, specs)
        else:
            inputs = args.media.absolute()
        for name, spec in specs.items():
            media.verify(inputs / name, spec)
        # Compile from the reviewed export, never from the whole developer tree.
        result = job / 'result'
        src = result / 'repository'
        release.sources(src)
        check((src / 'MEDIA.json').read_bytes() == (ROOT / 'MEDIA.json').read_bytes(),
              'exported media list changed')
        clean = job / 'build-source'
        shutil.copytree(src, clean)
        command = [sys.executable, '-I', 'scripts/make_portable.py', '--source', str(inputs)]
        if args.wheels:
            command += ['--wheels', str(args.wheels.absolute())]
        subprocess.run(command, cwd=clean, check=True)
        archive = clean / 'references' / 'portable' / (release.product.NAME + '.zip')
        release.assemble(result, archive)
        # Preserve only the clean export and finished assets in a new directory.
        out.mkdir(exist_ok=False)
        for folder in ('repository', 'assets'):
            shutil.copytree(result / folder, out / folder)
        shutil.copyfile(result / 'github-release.md', out / 'github-release.md')
        for line in (out / 'assets' / 'SHA256SUMS.txt').read_text('ascii').splitlines():
            expected, name = line.split('  ', 1)
            check(release.digest(out / 'assets' / name) == expected, 'output changed')
    print('Local build verified:', out)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    route = parser.add_mutually_exclusive_group(required=True)
    route.add_argument('--kit', type=Path, help='full L420-Setup ZIP, not the check ZIP')
    route.add_argument('--media', type=Path, help='folder with the seven matching input files')
    parser.add_argument('--name', default='developer-kit', help='new directory name under references')
    parser.add_argument('--wheels', type=Path, help='folder containing the pinned Windows wheels')
    build(parser.parse_args())
