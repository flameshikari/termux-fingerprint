#!/bin/sh
set -eu

timestamp=$(date +%s)
./gradlew --no-daemon --build-cache "-PbuildTimestamp=$timestamp" assembleDebug
apk="out/termux-fingerprint-$timestamp.apk"
mkdir -p out
cp app/build/outputs/apk/debug/app-debug.apk "$apk"
echo "Built $apk"
