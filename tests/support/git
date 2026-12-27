#!/bin/sh

if [ "$1" = "fetch" ]; then
    has_origin=0
    has_main=0
    for arg in "$@"; do
        [ "$arg" = "origin" ] && has_origin=1
        [ "$arg" = "main" ] && has_main=1
    done
    if [ "$has_origin" = "1" ] && [ "$has_main" = "1" ]; then
        exit 1
    fi
fi

exec /usr/bin/git "$@"
