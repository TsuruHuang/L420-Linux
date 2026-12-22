#!/bin/sh
# Used only by the local OpenSSH child. Do not answer key/host prompts.
case "$1" in
    *"password:"*) printf '%s\n' "$KIRIN_ONESHOT" ;;
    *) exit 1 ;;
esac
