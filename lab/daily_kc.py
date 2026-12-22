"""Exercise only new user tools on the isolated, disposable Daily guest."""
from unittest.mock import patch

from lab import jammy_daily as daily
from trial.system_build import replace


class Guest(daily.Guest):
    def parts(self,cfg,base):
        entry,files=super().parts(cfg,base)
        files['payload/usr/local/bin/test-kc']=(0o755,(daily.build.LAB.parent/'trial/daily_kc.py').read_bytes().replace(b'\r\n',b'\n'))
        return entry,files

    @classmethod
    def login_script(cls,src):
        body=super().login_script(src)
        body=replace(body,b'trap - EXIT\nas_user sh -ec',b'as_user sh -ec')
        body=replace(body,b'echo JAMMY-CODEX',b'trap - EXIT\necho JAMMY-CODEX')
        return replace(body,b'    codex --version | grep -F 0.178.0',br'''    grep -qw jammy_l420_lab /proc/cmdline
    test "$HOME" = /home/ubuntu
    mkdir -p "$HOME/bin"
    test ! -e "$HOME/bin/kirin-tools-v1"
    cp -R /opt/kirin-codex "$HOME/bin/kirin-tools-v1"
    cp /usr/local/bin/test-kc "$HOME/bin/kc"
    python3 -ISB -c "import os,runpy,pathlib; t=runpy.run_path(os.path.expanduser(\"~/bin/kc\")); assert t[\"trial\"](pathlib.Path.home(),\"/bin/sleep\",[\"12\"],b\"\",2)==\"app-wait\""
    "$HOME/bin/kc"
    "$HOME/bin/kc" ram --version | grep -F 0.178.0
    test "$(timeout 60 "$HOME/bin/kc" ram sandbox -- python3 -c "print(6*7)")" = 42
    "$HOME/bin/kc" home --version | grep -F 0.178.0
    # Drop only the VM-created replica. The seed also reserves 8 GiB for a different lab.
    python3 -ISB -c "import shutil; shutil.rmtree(\"bin/kirin-tools-v1\")"
    test "$(df --output=avail -B1 "$HOME" | tail -1)" -ge 2147483648
    codex --version | grep -F 0.178.0''')


if __name__=='__main__':
    with patch.object(daily,'Guest',Guest):
        daily.main()
