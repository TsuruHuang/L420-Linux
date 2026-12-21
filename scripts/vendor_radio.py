"""Collect fixed device software from UOS, never user Wi-Fi settings."""
import argparse
import getpass
import re
import json
import ipaddress
import sys
import tarfile
import io
from scripts import inspect_boot, collect

CACHE = collect.ROOT / 'references/network'
CFG = 'vendor/etc/cfg_noah_nr_vb.ini'
PREFIX = 'vendor/firmware/hi1105/pilot/'
NAMES = [CFG]+[PREFIX+n for n in ('wifi_cfg','bfgx_cfg','bfgx_and_wifi_cfg','VECTORS.bin',
                                  'RAM_VECTOR.bin','WL_ITCM.bin','PLAT_RAM_EXCEPTION.bin')]

# Independently recorded during the original UOS survey (ssh.log, lines 9484–9511).
HISI = {
    'sbin/wpa_supplicant': '861fd8848769dfdc092fb2924bf9a202fdc55bd51278840c50e3a990ecc2c037',
    'usr/lib/aarch64-linux-gnu/libssl.so.1.1': '3aa08d28281cf354e73cb7e43866b1ebc4ebddcd8bfdb04df2ea241520e33c95',
    'usr/lib/aarch64-linux-gnu/libcrypto.so.1.1': '8dafbdfaa89c50815edeccc8fcc37cd90824ef2191142022b44267030a86f5bd',
}
