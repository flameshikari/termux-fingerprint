#!/bin/sh
# Verify the built package with Termux userspace architectures on a CI host.
set -eu
deb=$1
helpers=$2
test "$(dpkg-deb -f "$deb" Version)" = "$3"
test "$(dpkg-deb -f "$deb" Architecture)" = all
test "$(dpkg-deb -f "$deb" Package)" = termux-fingerprint-helper
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
export DPKG_ROOT="$work/root"
dpkg-deb -R "$deb" "$DPKG_ROOT"
mkdir "$work/bin"
printf '%s\n' '#!/bin/sh' 'test "$1" = --print-architecture && echo "$TEST_ARCH"' > "$work/bin/dpkg"
chmod 755 "$work/bin/dpkg"
export PATH="$work/bin:$PATH"
tfp="$DPKG_ROOT/data/data/com.termux/files/usr/bin/tfp"
for pair in aarch64:arm64-v8a arm:armeabi-v7a x86_64:x86_64 i686:x86; do
    TEST_ARCH=${pair%:*} sh "$DPKG_ROOT/DEBIAN/postinst" configure
    test -x "$tfp"
    cmp "$tfp" "$helpers/fingerprint-${pair#*:}"
done
sh "$DPKG_ROOT/DEBIAN/postrm" remove
test ! -e "$tfp"
