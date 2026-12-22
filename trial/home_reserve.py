"""Shared by the offline UOS maintenance command and the station close hook."""
import os
import stat
import subprocess


def reserve_home(image, size, clean, free_min, exact=None):
    before = image.lstat()
    gap = size - before.st_blocks * 512
    if gap <= 0 and exact is None:
        return False
    if not (image.name == 'home.img' and image.resolve() == image
            and stat.S_ISREG(before.st_mode) and stat.S_IMODE(before.st_mode) == 0o600
            and before.st_uid == before.st_gid == 0 and before.st_nlink == 1
            and before.st_dev == image.parent.stat().st_dev and before.st_size == size
            and 0 < gap <= min(64 * 1024**2, size // 32)
            and (exact is None or gap == exact)):
        raise ValueError('unexpected reservation')
    fs = os.statvfs(image.parent)
    if fs.f_bavail * fs.f_frsize < free_min + gap:
        raise ValueError('low space')

    def audit():
        if subprocess.check_output(['losetup', '-j', str(image)], timeout=10).strip():
            raise ValueError('still mapped')
        clean()
        subprocess.run(['e2fsck', '-fn', str(image)], stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120, check=True)

    audit()
    fd = os.open(image, os.O_RDWR | os.O_NOFOLLOW)
    try:
        if os.fstat(fd)[:7] != before[:7] or os.fstat(fd).st_ctime_ns != before.st_ctime_ns:
            raise ValueError('home changed')
        os.posix_fallocate(fd, 0, size)
        os.fsync(fd)
    finally:
        os.close(fd)
    after = image.lstat()
    if before[:7] != after[:7] or after.st_blocks * 512 < size:
        raise ValueError('reservation incomplete')
    audit()
    return True
