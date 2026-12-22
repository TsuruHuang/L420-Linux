section "Activation package status"
for package in open-root activate-agent deepin-license-activator; do
    dpkg-query -W -f='${Package} ${Status} ${Version}\n' "$package"
    printf '%s query_rc=%s\n' "$package" "$?"
done
section "Local activation traces (metadata only)"
python3 -I -B -S -c '
import os, re, stat

def status(name, folder=None):
    try:
        mode = os.stat(name, dir_fd=folder, follow_symlinks=False).st_mode
    except FileNotFoundError:
        return "absent"
    except OSError as error:
        return type(error).__name__
    if stat.S_ISLNK(mode):
        return "symlink"
    if stat.S_ISREG(mode):
        return "file"
    return "directory" if stat.S_ISDIR(mode) else "other"

for label, path in (("last_log", "/tmp/uos-openroot-last.log"),
                    ("state", "/var/lib/ap-client"), ("work", "/var/tmp/ap-client")):
    print(label, status(path))

# Open only directories. Do not follow links or open any contained files.
try:
    names = [s for s in os.listdir("/tmp") if re.fullmatch(r"uos-openroot\.[0-9]+", s)]
except OSError as error:
    print("temp_scan", type(error).__name__)
else:
    print("temp_matches", len(names))
    for name in names:
        try:
            folder = os.open("/tmp/" + name, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
        except OSError as error:
            print("temp_dir", type(error).__name__)
            continue
        try:
            print("password_file", status("pw", folder))
        finally:
            os.close(folder)
'
section "Recent package actions and activation outcome (filtered locally)"
python3 -I -B -S -c '
import collections, os, re, stat, subprocess, time

def tail(path, limit):
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid not in (0, os.getuid()) or info.st_nlink != 1:
            raise ValueError("unexpected file")
        if path == "/tmp/uos-openroot-last.log":
            print("outcome_mtime_utc", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(info.st_mtime)))
        start = max(0, info.st_size - limit)
        return os.pread(fd, limit, start).splitlines(), start > 0
    finally:
        os.close(fd)

try:
    print("current_offset", time.strftime("%z"))
    rows, partial = tail("/var/log/dpkg.log", 2097152)
    action = re.compile(rb"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) (install|upgrade|remove|purge) "
                        rb"(open-root|activate-agent|deepin-license-activator)(?::[a-z0-9-]+)? ")
    events = [m.groups() for m in map(action.match, rows) if m]
    print("package_events", len(events), "tail_only", partial)
    for event in events[-8:]:
        print("package_event", *[field.decode("ascii") for field in event])
except (OSError, ValueError) as error:
    print("package_events", type(error).__name__)

try:
    rows, partial = tail("/tmp/uos-openroot-last.log", 65536)
    print("success_line", "\u6fc0\u6d3b\u6210\u529f".encode("utf-8") in rows, "tail_only", partial)
except (OSError, ValueError) as error:
    print("success_line", type(error).__name__)

def check_files(package):
    check = subprocess.run(["dpkg", "--verify-format=rpm", "--verify", package],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15)
    print(package, "verify_rc", check.returncode, "reports", len(check.stdout.splitlines()),
          "diagnostics", len(check.stderr.splitlines()))
    totals = collections.Counter()
    for line in check.stdout.splitlines():
        entry = re.fullmatch(rb"(\S{9}|missing)\s+(?:c )?(/[^\x00]+)", line)
        if not entry:
            totals["unknown_report"] += 1
            continue
        flags, path = entry.groups()
        kind = "checksum" if flags[2:3] == b"5" else "other"
        if flags == b"missing":
            kind = "missing"
        if path.startswith((b"/usr/", b"/etc/", b"/lib/", b"/opt/", b"/var/", b"/bin/", b"/sbin/")) and b"/../" not in path:
            if path in (b"/usr/bin/uos-activator-cmd", b"/usr/bin/uos-activator"):
                role = "cli" if path.endswith(b"-cmd") else "gui"
            elif path.startswith(b"/usr/share/"):
                role = "shared_data"
            elif path.endswith(b".service"):
                role = "service"
            elif path.startswith(b"/etc/"):
                role = "config"
            elif path.startswith(b"/var/"):
                role = "var_data"
            elif b".so" in os.path.basename(path):
                role = "library"
            else:
                role = "other"
            try:
                info = os.lstat(path)
                when = time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime(info.st_ctime))
                if stat.S_ISLNK(info.st_mode):
                    role = "link"
                elif not os.access(path, os.R_OK):
                    role = "unreadable"
            except OSError as error:
                when = type(error).__name__
            totals[" ".join((kind, role, when))] += 1
        else:
            totals[kind + " unclassified"] += 1
    for label, count in totals.most_common(20):
        print("report_group", label, count)

for package in ("deepin-license-activator", "deepin-elf-verify"):
    try:
        check_files(package)
    except (OSError, subprocess.TimeoutExpired) as error:
        print(package, "verify", type(error).__name__)
'
