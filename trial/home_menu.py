"""Appended to the verified boot_files.py helpers by the Windows controller."""


def apply(mode, spec, stream):
    extra=Path("/boot/kirin-home.gz")
    image=spec["image"]
    menu=spec["menu"]
    previous=spec["network_menu"]

    def baseline():
        checked_stock(spec)
        require(digest(IMAGE)==spec["offline"]["image"]["sha256"] and
                digest(LAN)==spec["previous_lan"] and
                digest(NETWORK)==spec["network_image"]["sha256"], "network changed")
    baseline()
    require(mode in ("install","verify","remove"),"operation")
    if mode=="install":
        require(digest(MENU)==previous["sha256"] and not os.path.lexists(str(extra)), "preexisting")
        fs=os.statvfs("/boot")
        require(1024<image["size"]<256*1024 and fs.f_bavail*fs.f_frsize>image["size"]+256*1024*1024,
                "size or space")
        add_file(extra,image["size"],image["sha256"],stream)
        try:
            raw=stream.read(menu["size"])
            require(raw[:previous["size"]]==MENU.read_bytes() and not stream.read(1)
                    and hashlib.sha256(raw).hexdigest()==menu["sha256"] and
                    raw.count(b" /kirin-home.gz")==1, "menu mismatch")
            baseline()
            swap_menu(previous["sha256"],raw)
        except Exception:
            if digest(MENU)==previous["sha256"]:
                remove_exact(extra,image["sha256"])
            raise
    require(digest(extra)==image["sha256"] and digest(MENU)==menu["sha256"],"home changed")
    check_menu(MENU)
    if mode=="remove":
        old=MENU.read_bytes()[:previous["size"]]
        require(hashlib.sha256(old).hexdigest()==previous["sha256"],"rollback")
        swap_menu(menu["sha256"],old)
        remove_exact(extra,image["sha256"])
    baseline()
    print("KIRIN-TRIAL-OK "+mode,flush=True)
