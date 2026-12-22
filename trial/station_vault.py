"""Single-user login and one optional encrypted WPA2 record in the separate station root."""
import hashlib
import os
from pathlib import Path
import re
import secrets
import stat
import tempfile
import termios
import time

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

CONTEXT = b'kirin-station-wifi-v1'
RECORD = re.compile(rb'(?:[a-f0-9]{2}){1,32} [a-f0-9]{64}')
LOGIN = Path('/etc/kirin/station.login')


def store(path, data, initial=False):
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as file:
        tmp = Path(file.name)
        os.fchmod(file.fileno(),0o600)
        file.write(data)
        file.flush()
        os.fsync(file.fileno())
    try:
        if initial:
            os.link(tmp,path)
        else:
            os.replace(tmp,path)
    finally:
        tmp.unlink(missing_ok=True)
    d = os.open(path.parent,os.O_DIRECTORY)
    try:
        os.fsync(d)
    finally:
        os.close(d)


def open_session(path, password, create=False):
    if create:
        if not 10 <= len(password) <= 128 or not password.isascii():
            raise ValueError('passphrase length')
        salt = secrets.token_bytes(16)
    else:
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or
                info.st_mode & 0o077 or not 44 <= info.st_size <= 174):
            raise ValueError('login file')
        raw = path.read_bytes()
        salt = raw[:16]
    key = hashlib.scrypt(password,salt=salt,n=32768,r=8,p=1,maxmem=64*1024**2,dklen=32)
    cipher = AESGCM(key)

    def save(record, first=False):
        if record and not RECORD.fullmatch(record):
            raise ValueError('invalid profile')
        nonce = secrets.token_bytes(12)
        store(path,salt+nonce+cipher.encrypt(nonce,record,CONTEXT),first)

    if create:
        save(b'',True)
        return save,b''
    data = cipher.decrypt(raw[16:28],raw[28:],CONTEXT)
    if data and not RECORD.fullmatch(data):
        raise ValueError('invalid saved profile')
    return save,data


def unlock():
    with open('/dev/tty1','r+b',buffering=0) as device:
        def read(prompt):
            old = termios.tcgetattr(device)
            new = termios.tcgetattr(device)
            new[3] &= ~(termios.ECHO | termios.ECHONL)
            termios.tcsetattr(device,termios.TCSAFLUSH,new)
            try:
                device.write(prompt)
                data = device.readline(130)
            finally:
                termios.tcsetattr(device,termios.TCSAFLUSH,old)
                device.write(b'\n')
            if not data.endswith(b'\n') or not all(32<=c<=126 for c in data[:-1]):
                return b''
            return data[:-1]

        while True:
            if not LOGIN.exists():
                device.write(b'New Ubuntu desktop password. Use 10-128 English characters. Hidden input.\n')
                password = read(b'Create password: ')
                if len(password)>=10 and password==read(b'Repeat password: '):
                    return open_session(LOGIN,password,True)
                device.write(b'Too short or passwords differ. Try again.\n')
            else:
                password = read(b'Ubuntu desktop password (hidden, empty returns to UOS): ')
                if not password:
                    return None
                try:
                    return open_session(LOGIN,password)
                except InvalidTag:
                    device.write(b'Could not unlock. Please try again.\n')
                    time.sleep(2)
