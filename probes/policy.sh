section "Access and execution limits"
id
umask
grep -E '^(Cap|Seccomp|NoNewPrivs)' /proc/self/status
cat /proc/self/limits
ls -l /proc/self/ns
cat /proc/self/cgroup
show /proc/sys/kernel/unprivileged_userns_clone /proc/sys/user/max_user_namespaces /proc/sys/kernel/dmesg_restrict /proc/sys/kernel/kptr_restrict /proc/sys/kernel/yama/ptrace_scope /sys/kernel/security/lsm /sys/kernel/security/elfverify/status /sys/kernel/security/lockdown /sys/fs/selinux/enforce
ls -ld /sys/kernel/security /sys/kernel/security/elfverify /usr/bin/sudo /usr/bin/bwrap /usr/bin/unshare
for path in /boot /boot/grub/grub.cfg /proc/config.gz /sys/firmware/fdt /dev/sdd /dev/sdd4 /recovery /dev/mali0 /dev/dri/card0 /dev/dri/renderD128; do
    r=-; w=-; x=-
    [ ! -r "$path" ] || r=r
    [ ! -w "$path" ] || w=w
    [ ! -x "$path" ] || x=x
    echo "access $r$w$x $path"
done
sudo -n -l </dev/null
echo "sudo list rc=$?"
