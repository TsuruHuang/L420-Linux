"""Only project-owned /boot files. Publish a usable menu before retiring unreferenced files."""


def apply(mode, spec, stream):
    bundle = Path("/boot/kirin-gnome.gz")
    before, after, image = spec["desktop_menu"], spec["menu"], spec["image"]
    retired = [(IMAGE, "ubuntu-ram"), (LAN, "ubuntu-lan"), (Path("/boot/kirin-home.gz"), "home"),
               (Path("/boot/kirin-system.gz"), "system")]
    saved = spec["retired"]
    expected = [spec["offline"]["image"]["sha256"], spec["previous_lan"],
                spec["home_image"]["sha256"], spec["linked_image"]["sha256"]]
    require([saved[key]["sha256"] for _, key in retired] == expected, "archive mismatch")

    def baseline():
        checked_stock(spec)
        for path, key in [(NETWORK, "network_image"), (Path("/boot/kirin-panel.gz"), "panel_image"),
                          (Path("/boot/kirin-panel-kms.gz"), "kms_image"),
                          (Path("/boot/kirin-desktop.gz"), "desktop_image")]:
            require(digest(path) == spec[key]["sha256"], "shared attachment changed")

    def check_retired(optional=False):
        for path, key in retired:
            if not optional or os.path.lexists(str(path)):
                require(digest(path) == saved[key]["sha256"], "old attachment changed")

    def space(size):
        fs = os.statvfs("/boot")
        require(fs.f_bavail*fs.f_frsize > size+256*1024*1024, "free space")

    def read_menu(record):
        data = stream.read(record["size"])
        require(len(data) == record["size"] and hashlib.sha256(data).hexdigest() == record["sha256"]
                and not stream.read(1), "menu transfer")
        return data

    require(mode in ("install", "verify", "remove"), "operation")
    baseline()
    if mode == "install":
        require(digest(MENU) == before["sha256"] and not os.path.lexists(str(bundle)), "preexisting")
        check_retired()
        require(60000000 < image["size"] < 150000000 and 1000 < after["size"] < 8192, "size")
        space(image["size"])
        add_file(bundle, image["size"], image["sha256"], stream)
        try:
            data = read_menu(after)
            old = MENU.read_bytes()
            keep = old[:old.index(b"menuentry ")]+old[old.rindex(b"menuentry "):]
            require(data.startswith(keep) and data.count(b"menuentry ") == 2 and
                    data.count(b" kirin_gnome rdinit=/gnome-init") == 1 and
                    data.count(b"initrd /kirin-ubuntu-net.gz /kirin-panel.gz /kirin-panel-kms.gz "
                               b"/kirin-desktop.gz /kirin-gnome.gz" + b"\n") == 1 and
                    all(path.name.encode() not in data for path, _ in retired), "compact menu")
            baseline()
            check_retired()
            swap_menu(before["sha256"], data)
        except Exception:
            if digest(MENU) == before["sha256"]:
                remove_exact(bundle, image["sha256"])
            raise
    require(digest(bundle) == image["sha256"] and digest(MENU) == after["sha256"], "GNOME changed")
    check_menu(MENU)
    baseline()
    if mode == "install":
        check_retired()
        for path, key in retired:
            require(digest(MENU) == after["sha256"], "menu changed")
            remove_exact(path, saved[key]["sha256"])
    if mode == "remove":
        # Can also restore after partial retirement. Never replace an unexpected existing file.
        check_retired(optional=True)
        space(sum(saved[k]["size"] for path, k in retired if not os.path.lexists(str(path))))
        for path, key in retired:
            rec = saved[key]
            if os.path.lexists(str(path)):
                require(hashlib.sha256(stream.read(rec["size"])).hexdigest() == rec["sha256"], "copy")
            else:
                add_file(path, rec["size"], rec["sha256"], stream)
        old = read_menu(before)
        baseline()
        check_retired()
        swap_menu(after["sha256"], old)
        remove_exact(bundle, image["sha256"])
    else:
        require(all(not os.path.lexists(str(p)) for p, _ in retired), "retirement incomplete")
    baseline()
    print("KIRIN-TRIAL-OK "+mode, flush=True)
