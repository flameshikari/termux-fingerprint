Run `./tests/run.sh` on Linux with a C compiler, Python 3 and JDK 21.

The tests cover the native CLI, installer, socket delivery, legacy JSON delivery
and the exchange between the Java sender and C receiver. They replace Android's
`am` command with a local test peer; fingerprint prompts and Android sandbox
permissions still need testing on a device.
