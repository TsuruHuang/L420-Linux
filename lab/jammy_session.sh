# Continue the GDM login test from noble_check.sh, with the Jammy package set.
test "$(dpkg-query -W -f='${Version}' systemd)" = 249.11-0ubuntu3.23
test "$(dpkg-query -W -f='${db:Status-Status}' ubuntu-desktop)" = installed
test ! -e /swapfile
test "$(wc -l </proc/swaps)" -eq 1
test "$(systemctl is-enabled mkswap.service)" = masked
test "$(systemctl is-enabled swapfile.swap)" = masked
test "$(systemctl is-enabled ssh.service)" = masked
dpkg-query -L wpasupplicant | grep -qx /sbin/wpa_supplicant
dpkg-statoverride --list /sbin/wpa_supplicant
test ! -x /usr/sbin/wpa_supplicant
test "$(ls /dev/vd*)" = /dev/vda
locale -a | grep -i '^zh_CN' || echo JAMMY-NO-ZH-LOCALE
as_user fc-match ':lang=zh-cn'
dpkg-query -W language-pack-gnome-zh-hans fonts-noto-cjk ibus-libpinyin
echo JAMMY-USER
if grep -qw first_boot /proc/cmdline; then
    test ! -e /usr/bin/tree
    DEBIAN_FRONTEND=noninteractive apt-get -qy --no-download --no-remove -o Dpkg::Use-Pty=0 install tree
    as_user mkdir -p /home/labuser/.config/systemd/user
    as_user sh -c 'cat > /home/labuser/.config/systemd/user/jammy-worker.service' <<'EOF'
[Unit]
Description=Harmless test job for the lab user
[Service]
ExecStart=/usr/bin/sleep 1200
[Install]
WantedBy=default.target
EOF
    as_user systemctl --user daemon-reload
    as_user systemctl --user enable --now jammy-worker
    echo JAMMY-APP-INSTALLED
else
    test "$(cat /etc/noble-proof)" = installed
    test "$(as_user cat /home/labuser/document)" = personal
    echo JAMMY-READBACK
fi
test "$(dpkg-query -W -f='${db:Status-Status}' tree)" = installed
as_user tree --version
as_user tree /home/labuser -L 1 | grep document
apt-get -q check
audit=$(dpkg --audit)
test -z "$audit"
as_user systemctl --user is-active --quiet jammy-worker.service
as_user sh -ec '
    cd "$HOME"
    export PATH=/opt/codex-lab/bin:/opt/codex-lab/codex-path:$PATH
    export CODEX_HOME="$HOME/.codex"
    mkdir -p -m 700 "$CODEX_HOME"
    git --version
    codex --version
    codex exec --help | rg -q "codex exec"
    test "$(timeout 60 codex sandbox -- python3 -c "print(6*7)")" = 42
    echo SANDBOX-PASS
'
echo JAMMY-CODEX
as_user systemd-run --user --unit=jammy-files /usr/bin/nautilus --new-window /home/labuser
for i in $(seq 1 70); do
    if as_user busctl --user --no-pager status org.gnome.Nautilus >/dev/null 2>&1; then break; fi
    sleep 2
done
as_user busctl --user --no-pager status org.gnome.Nautilus >/dev/null
echo JAMMY-FILES
sleep 42
as_user systemctl --user is-active --quiet jammy-worker.service
echo JAMMY-WORKER
systemctl --failed --no-pager
for unit in systemd-modules-load.service multipathd.service; do
    if systemctl is-failed --quiet "$unit"; then
        journalctl -b -u "$unit" --no-pager -n 10
    fi
done
if pgrep -x wpa_supplicant; then exit 1; fi
test "$(wc -l </proc/swaps)" -eq 1
trap - EXIT
echo JAMMY-POWERDOWN
systemctl poweroff
