#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
trap 'exit 1' HUP INT TERM

sh -n termux/install.sh
python3 -B -m unittest discover -s tests -v
cc -std=c11 -O2 -Wall -Wextra -Werror -DFINGERPRINT_DEADLINE_MS=3000 \
    termux/fingerprint.c -o "$work/fingerprint"
javac -encoding UTF-8 -d "$work/classes" \
    app/src/main/java/pw/hexed/fingerprint/ResultSender.java \
    tests/java/pw/hexed/fingerprint/ResultSenderTest.java
java -cp "$work/classes" pw.hexed.fingerprint.ResultSenderTest "$work/fingerprint"
