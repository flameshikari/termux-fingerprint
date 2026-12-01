# Termux Fingerprint

<img align="left" src=".github/preview.gif" width="160" alt="Fingerprint prompt in Termux"><img align="left" src=".github/preview-gap.svg" width="16" height="357" alt="">

[![GitHub](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fapi.github.com%2Frepos%2Fflameshikari%2Ftermux-fingerprint%2Freleases%2Flatest&query=%24.name&label=GitHub&logo=github&color=blue)](https://github.com/flameshikari/termux-fingerprint/releases/latest)
[![Google Play](https://img.shields.io/badge/Google_Play-414141?logo=googleplay&logoColor=white)](https://play.google.com/store/apps/details?id=pw.hexed.fingerprint)
[![Privacy](https://img.shields.io/badge/Privacy-555)](https://tfp.hexed.pw/privacy/)

On Android 14, the fingerprint prompt can flash and disappear when Termux:API requests authentication before its window gains focus ([termux/termux-api#661](https://github.com/termux/termux-api/issues/661)). Termux Fingerprint offers two ways to solve this problem with the same APK:

**[LSPosed module](#-lsposed)** — The module fixes the issue at its source in Termux:API. Once enabled, `termux-fingerprint` works as usual without any additional scripts.

**[Standalone app with a native helper](#-standalone)** — The helper launches the app from Termux. The app shows its own fingerprint prompt and sends the result back to the terminal. This works without LSPosed.

<br clear="left">

## 🚀 Usage

Install the APK using either download button above, then choose your setup below.

### 🧩 LSPosed

1. In LSPosed or a compatible manager such as Vector, enable **Termux Fingerprint** (version 3.0.0 or later). Select **Termux:API** (`com.termux.api`) as its scope.
2. Open **Android Settings → Apps → Termux:API → Force stop**. Repeat this after updating the module so the next command loads the new version.
3. Run `termux-fingerprint` in Termux and touch the sensor. Look for `"auth_result": "AUTH_RESULT_SUCCESS"` in the output.

> [!TIP]
> If the command is missing, install the **Termux:API** Android add-on from the same source as Termux, then run `pkg install termux-api` in the terminal.

### 📱 Standalone

On Android 12 or later, install the Termux Fingerprint APK and enroll a Class 3 (strong) biometric. Run the interactive installer in a Termux session:

```sh
curl -fsSL tfp.hexed.pw | sh
```

Select **OK** to install the universal `termux-fingerprint-helper` package. It selects the binary for your architecture and installs the `tfp` command at `$PREFIX/bin/tfp`. Choose **Exit** to return to the shell, then run `tfp` from any directory to test it.

The helper prints JSON and exits with status `0` after a successful scan or `1` on failure, cancellation or timeout. Authentication uses a loopback connection with a per-request token and requires no `nc`, `jq` or temporary files.

To update the helper, run `tfp -u` and choose **Upgrade**. If your scripts or SSH configuration still call `~/.ssh/bin/fingerprint`, change those calls to `tfp` after installing the package. Use `tfp -h` to see the available options.

Use the exit status in a script to run a command after a successful scan:

```sh
tfp -S && gpg --decrypt secrets.gpg
```

From an SSH session into the phone, use `tfp --allow-ssh` and touch the sensor on the phone.

If you tap the app icon, you can test the sensor directly. Launch the helper from Termux when you need the result in the shell.

## 🔑 SSH Usage Examples

### 🔐 tergent

Install the Termux:API Android add-on, then install tergent and generate an SSH key:

```sh
pkg install openssh termux-api tergent
termux-keystore generate my-ssh-key -a EC -s 256 -u 10
ssh-keygen -D "$PREFIX/lib/libtergent.so"
```

Add the public key to the remote account's `~/.ssh/authorized_keys`. In your local `~/.ssh/config`, use one of the examples below and replace `bastion.example.com` with your host.

**With LSPosed:** call `termux-fingerprint` directly; the standalone helper is not needed.

```ssh-config
Match host bastion.example.com exec "termux-fingerprint | grep -q AUTH_RESULT_SUCCESS"
    PKCS11Provider /data/data/com.termux/files/usr/lib/libtergent.so
```

**Standalone:** use the installed helper:

```ssh-config
Match host bastion.example.com exec "tfp -S"
    PKCS11Provider /data/data/com.termux/files/usr/lib/libtergent.so
```

Connect with `ssh user@bastion.example.com`. Both examples check fingerprint authentication before enabling the provider.

### 🔌 ssh-android-agent

Install the Termux:API Android add-on and run `pkg install openssh termux-api`. Build or copy `ssh-android-agent` into your `PATH` using its [setup instructions](https://github.com/haraldh/ssh-android-agent#termux-setup), then generate a key:

```sh
ssh-android-agent setup
```

Add the public key it prints to the remote account's `~/.ssh/authorized_keys`. Start the agent in your Termux session:

```sh
ssh-android-agent serve &
export SSH_AUTH_SOCK="$TMPDIR/ssh-android-agent.sock"
ssh user@bastion.example.com
```

The agent calls `termux-fingerprint` before each signature.

## 🛠️ Build

Build the debug APK with Docker Compose:

```sh
docker compose up --build
```

Output: `out/termux-fingerprint-<unixtime>.apk`. Both `versionCode` and `versionName` use the same Unix timestamp in seconds.
