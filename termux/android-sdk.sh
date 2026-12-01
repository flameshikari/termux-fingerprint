#!/bin/sh
set -eu

prepare_sdk() (
    flock -x 9
    tools="$ANDROID_HOME/cmdline-tools"
    manager="$tools/latest/bin/sdkmanager"
    if [ ! -x "$manager" ] && [ -x "$tools/bin/sdkmanager" ]; then
        # Reuse the SDK volume from the previous Compose image.
        manager="$tools/bin/sdkmanager"
    fi
    if [ ! -x "$manager" ]; then
        mkdir -p "$tools"
        work=$(mktemp -d "$tools/.download.XXXXXX")
        trap 'rm -rf "$work"' EXIT
        cd "$work"
        curl -fLsS --retry 3 -o tools.zip https://dl.google.com/android/repository/commandlinetools-linux-15641748_latest.zip
        echo 'a66d5ef0238fc0162e9c1446602ce0dd41702d4dd7a94d2ce42d12b7f80baf7e  tools.zip' | sha256sum -c -
        jar xf tools.zip
        chmod +x cmdline-tools/bin/*
        mv cmdline-tools "$tools/latest"
    fi
    if [ ! -s "$ANDROID_HOME/platforms/android-36/android.jar" ] ||
       [ ! -x "$ANDROID_HOME/build-tools/34.0.0/aapt2" ] ||
       [ ! -x "$ANDROID_HOME/platform-tools/adb" ]; then
        yes | "$manager" --sdk_root="$ANDROID_HOME" --licenses >/dev/null
        "$manager" --sdk_root="$ANDROID_HOME" 'platforms;android-36' 'build-tools;34.0.0' platform-tools
        test -s "$ANDROID_HOME/platforms/android-36/android.jar"
        test -x "$ANDROID_HOME/build-tools/34.0.0/aapt2"
        test -x "$ANDROID_HOME/platform-tools/adb"
    fi
)

prepare_sdk 9>"$ANDROID_HOME/.setup.lock"
export PATH="$ANDROID_HOME/platform-tools:$ANDROID_HOME/cmdline-tools/latest/bin:$ANDROID_HOME/cmdline-tools/bin:$PATH"
exec "$@"
