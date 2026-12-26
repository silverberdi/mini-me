#!/bin/sh

if [ "$1" = "fetch" ] && [ "$2" = "origin" ] && [ "$3" = "main" ]; then
    exit 1
fi

exec /usr/bin/git "$@"
