# Appended to setup.py ONLY inside the QEMU fixture.
write('etc/systemd/system/noble-check.service',
      '[Unit]\nAfter=systemd-logind.service kirin-debug.service\n'
      '[Service]\nExecStart=/usr/local/sbin/noble-check\n'
      'StandardOutput=tty\nStandardError=tty\nTTYPath=/dev/ttyAMA0\n')
link(units/'graphical.target.wants/noble-check.service','../noble-check.service')
