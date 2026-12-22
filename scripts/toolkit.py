"""Build a user-only offline ARM64 CLI bundle on Windows, never on the laptop."""
import argparse
import io
import json
import subprocess
import tarfile
from lab.build import check, download, get
from scripts.collect import digest, ROOT
from scripts import offline_net

CACHE = ROOT / 'references/toolkit'
BUNDLE = CACHE / 'tools.tar'
CODEX = 'https://github.com/openai/codex/releases/download/rust-v0.178.0/codex-package-aarch64-unknown-linux-musl.tar.gz'
CODEX_SHA = 'bff839b7a3e92e73b3258f3edf5c518ce2c14d25541430f1e74f8bbb2fcaeb5c'
DEST = '/home/ubuntu/kirin-tools-v1'
ENV = f"""export PATH={DEST}/bin:{DEST}/codex-path:$PATH
export GIT_TEMPLATE_DIR={DEST}/templates GIT_PAGER=cat
"""


def stage(fetch=False):
    CACHE.mkdir(exist_ok=True)
    git = offline_net.inputs(('git',))['git']
    deb, codex = CACHE/'git.deb', CACHE/'codex.tgz'
    if fetch:
        download(deb, offline_net.URL + git['Filename'], git['SHA256'])
        download(codex, CODEX, CODEX_SHA)
    offline_net.verify(deb, git)
    check(digest(codex.read_bytes()) == CODEX_SHA, 'wrong Codex package')
    data = subprocess.check_output(['tar.exe', '-xOf', deb, 'data.tar.zst'])
    from scripts.archive_zstd import decompress
    data = decompress(data)
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        binary = get(archive, 'usr/bin/git')
        check(binary[:6] == b'\x7fELF\x02\x01' and binary[18:20] == b'\xb7\0', 'ARM64 Git required')
        exclude = get(archive, 'usr/share/git-core/templates/info/exclude')
        copyright_text = get(archive, 'usr/share/doc/git/copyright')
    with tarfile.open(BUNDLE, 'w') as out:
        for name, raw in [('bin/git', binary), ('templates/info/exclude', exclude),
                          ('git-copyright', copyright_text), ('env', ENV.encode()),
                          ('codex.tgz', codex.read_bytes())]:
            entry = tarfile.TarInfo(name)
            entry.mode = 0o700 if name == 'bin/git' else 0o600
            entry.size = len(raw)
            out.addfile(entry, io.BytesIO(raw))
    return dict(git=git, codex=CODEX, codex_sha256=CODEX_SHA,
                sha256=digest(BUNDLE.read_bytes()), size=BUNDLE.stat().st_size)


def installer(sha):
    import re
    check(re.fullmatch('[a-f0-9]{64}', sha), 'bundle hash')
    return f"""set -eu
umask 077
test "$(id -u)" = 1000
test -f /run/kirin-home-ready
test "$(findmnt -nro FSTYPE -M /home/ubuntu)" = ext4
test ! -x /run/kirin-private
test "$(wc -l < /proc/swaps)" = 1
test "$(stat -c %u /home/ubuntu)" = 1000
test "$(df -BM --output=avail /home/ubuntu | tail -1 | tr -dc 0-9)" -gt 850
cd /home/ubuntu
test ! -e {DEST} && test ! -L {DEST} || exit 2
test -f "$1" && test ! -L "$1"
echo "{sha}  $1" | sha256sum -c - >/dev/null
work=$(mktemp -d /home/ubuntu/.kirin-stage.XXXXXXXX)
tar --no-same-owner -xf "$1" -C "$work"
cd "$work"
echo "{CODEX_SHA}  codex.tgz" | sha256sum -c - >/dev/null
tar --no-same-owner -xzf codex.tgz
rm codex.tgz
bin/git --version
bin/codex --version
codex-path/rg --version | head -1
cd /home/ubuntu
mv -nT "$work" {DEST}
test ! -d "$work"
sync -f {DEST}
echo KIRIN-TOOLS-INSTALLED
"""


SMOKE = f"""set -eu
test "$(id -u)" = 1000
test "$(findmnt -nro FSTYPE -M /home/ubuntu)" = ext4
umask 077
work=$(mktemp -d /home/ubuntu/.kirin-check.XXXXXXXX)
readonly work
trap 'cd / && python3 -I -B -c "import shutil,sys; shutil.rmtree(sys.argv[1])" "$work"' EXIT
export HOME="$work"
export CODEX_HOME="$HOME/.codex" GIT_CONFIG_NOSYSTEM=1
mkdir -m 700 "$CODEX_HOME"
cd "$HOME"
{ENV}
git --version
codex --version
codex --help > help.txt
rg -q 'Codex CLI' help.txt
codex exec --help > exec.txt
rg -q 'codex exec' exec.txt
git init -q -b main demo
cd demo
echo 'print(6 * 7)' > demo.py
git add demo.py
git -c user.name=Demo -c user.email=demo@example.invalid commit -qm test
test "$(git show HEAD:demo.py | python3)" = 42
git fsck --no-progress
test "$(timeout 20 codex sandbox -- python3 demo.py)" = 42
echo KIRIN-SANDBOX-PASS
echo KIRIN-TOOLS-PASS
"""


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fetch', action='store_true')
    print(json.dumps(stage(parser.parse_args().fetch), indent=2))
