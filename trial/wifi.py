#!/usr/bin/python3 -I
"""Local-only Wi-Fi prompt. Never put a password into argv, history or a file."""
import getpass
import hashlib
import os
import socket
import sys
from pathlib import Path


def main():
    if not os.isatty(0) or os.ttyname(0)!='/dev/tty1':
        sys.exit('Use the built-in keyboard.')
    if not Path('/run/kirin-radio').is_socket():
        sys.exit('Check: cat /run/radio-status')
    name=input('Wi-Fi name (WPA2 Personal): ').encode()
    if not 1 <= len(name) <= 32:
        sys.exit('Invalid name length')
    pwd=getpass.getpass('Wi-Fi password (hidden): ').encode()
    if not 8<=len(pwd)<=63:
        sys.exit('Expected 8 to 63 bytes')
    key=hashlib.pbkdf2_hmac('sha1',pwd,name,4096,32).hex()
    del pwd
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(155)
        s.connect('/run/kirin-radio')
        s.sendall((name.hex()+' '+key+'\n').encode())
        print('Connecting. Please wait ...')
        try:
            print(s.recv(256).decode().strip() or 'Not connected.')
        except TimeoutError:
            sys.exit('Wireless service is not responding. Do not retry. Check: cat /run/radio-status')


if __name__=='__main__':
    main()
