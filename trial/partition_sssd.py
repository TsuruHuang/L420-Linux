"""Skip only the unconfigured SSSD startup on Independent. Leave all account files intact."""
import os
from pathlib import Path


def standalone_login(root):
    cfg=root/'etc/sssd'
    snippets=cfg/'conf.d'
    wants=root/'etc/systemd/system/multi-user.target.wants'
    link=wants/'sssd.service'
    for directory in (cfg,snippets,wants):
        if (directory.resolve()!=directory or not directory.is_dir() or
                directory.stat().st_uid!=0 or directory.stat().st_mode&0o022):
            return False
    if os.path.lexists(cfg/'sssd.conf') or any(snippets.iterdir()):
        return False
    if not link.is_symlink() or link.lstat().st_uid!=0 or os.readlink(link)!='/lib/systemd/system/sssd.service':
        return False
    link.unlink()
    return True
