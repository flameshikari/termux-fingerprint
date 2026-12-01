#!/bin/sh
# Usage: build-deb.sh HELPER_DIRECTORY VERSION OUTPUT_DIRECTORY
set -eu
helpers=$1
version=$2
output=$3
name=termux-fingerprint-helper
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
trap 'exit 1' HUP INT TERM
mkdir -p "$output"
root="$work/package"
prefix="$root/data/data/com.termux/files/usr"
lib="$prefix/libexec/$name"
mkdir -p "$root/DEBIAN" "$prefix/bin" "$lib" "$work/binaries"
for pair in aarch64:arm64-v8a arm:armeabi-v7a x86_64:x86_64 i686:x86; do
    binary="$helpers/fingerprint-${pair#*:}"
    test -s "$binary"
    install -m755 "$binary" "$work/binaries/${pair%:*}"
done
tar -cf "$lib/binaries.tar" -C "$work/binaries" aarch64 arm x86_64 i686
ln -s "../libexec/$name/active" "$prefix/bin/$name"
ln -s "$name" "$prefix/bin/tfp"
for script in postinst postrm; do
    install -m755 "$(dirname "$0")/$script" "$root/DEBIAN/$script"
done
cat > "$root/DEBIAN/control" <<CONTROL
Package: $name
Version: $version
Architecture: all
Depends: tar
Maintainer: flameshikari <flameshikari@users.noreply.github.com>
Description: Request biometric authentication from the Termux Fingerprint app.
CONTROL
dpkg-deb --root-owner-group -Zxz --build "$root" "$work/$name.deb"
install -m644 "$work/$name.deb" "$output/$name.deb"
