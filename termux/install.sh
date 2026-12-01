#!/bin/sh
# Install the native helper for this Termux architecture.
set -eu

if [ -z "${PREFIX:-}" ] || ! command -v pkg >/dev/null 2>&1; then
    echo 'Run this installer in a Termux session.' >&2
    exit 1
fi

# Use Termux's userspace architecture, which can differ from the kernel's.
arch=$(dpkg --print-architecture)
case "$arch" in
    aarch64|arm|x86_64|i686) ;;
    *) echo 'Unsupported Termux architecture.' >&2; exit 1 ;;
esac

if [ "$#" -ne 0 ]; then
    echo 'Usage: install.sh (downloads the package for this Termux architecture)' >&2
    exit 1
fi
name=termux-fingerprint-helper
url="https://tfp.hexed.pw/packages/$name.deb"
if ! ( : </dev/tty ) 2>/dev/null; then
    echo 'An interactive terminal is required. For SSH, use ssh -t.' >&2
    exit 1
fi
if ! command -v dialog >/dev/null 2>&1; then
    pkg install dialog </dev/tty >/dev/tty
fi

show_dialog() {
    dialog_status=0
    dialog "$@" || dialog_status=$?
    clear >/dev/tty 2>/dev/null || :
    return "$dialog_status"
}

size=$(stty size </dev/tty 2>/dev/null) || size=
rows=${size%% *}
case "$rows" in ''|*[!0-9]*|0) rows=0 ;; esac

confirm() {
    message=$1
    shift
    width=$((${#message} + 6))
    columns=${size##* }
    case "$columns" in
        ''|*[!0-9]*) ;;
        *) if [ "$columns" -gt 0 ] && [ "$width" -gt "$columns" ]; then width=-1; fi ;;
    esac
    height=8
    if [ "$width" -eq -1 ]; then height=0; fi
    if [ "$rows" -gt 0 ] && [ "$rows" -lt 9 ]; then height=0; fi
    show_dialog --no-shadow --title 'Termux Fingerprint' "$@" --yesno "\n$message" "$height" "$width"
}

prompt="Install $name ($arch) in Termux?"

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
trap 'exit 1' HUP INT TERM
manage_helper() {
    if [ "$operation" = uninstall ]; then
        dpkg -r "$name"
        echo "Removed $name."
        return
    fi
    if [ "$PREFIX" != /data/data/com.termux/files/usr ]; then
        echo 'This package requires the standard Termux prefix.' >&2
        exit 1
    fi
    deb="$work/helper.deb"
    echo "Downloading $name ($arch)..."
    curl -fsSL "$url" -o "$deb"
    if [ "$(dpkg-deb -f "$deb" Package)" != "$name" ] ||
       [ "$(dpkg-deb -f "$deb" Architecture)" != all ]; then
        echo 'Unexpected package name or architecture.' >&2
        exit 1
    fi
    if [ "$operation" = upgrade ]; then
        version=$(dpkg-deb -f "$deb" Version)
        if dpkg --compare-versions "$version" lt "${installed#installed }"; then
            echo "Downloaded version $version is older than ${installed#installed }." >&2
            exit 1
        fi
    fi
    dpkg -i "$deb"
    echo 'Installed. Run tfp to authenticate.'
}

while :; do
    operation=install
    installed=$(dpkg-query -W -f='${db:Status-Status} ${Version}' "$name" 2>/dev/null) || installed=
    case "$installed" in
        'installed '*)
            choice=0
            confirm "$name ${installed#installed } is installed." --yes-label Upgrade --extra-button \
                --extra-label Uninstall --no-label Exit </dev/tty >/dev/tty 2>&1 || choice=$?
            case "$choice" in
                0) operation=upgrade ;;
                3) operation=uninstall ;;
                1|255) exit 0 ;;
                *) exit 1 ;;
            esac
            ;;
        *)
            confirm "$prompt" --yes-label OK --no-label Exit </dev/tty >/dev/tty 2>&1 || {
                case $? in 1|255) exit 0 ;; *) exit 1 ;; esac
            }
            ;;
    esac

    # Keep the installer's exit status independent of the dialog's OK button.
    output_width=0
    columns=${size##* }
    case "$columns" in
        ''|*[!0-9]*) ;;
        *) output_width=$((columns * 4 / 5)) ;;
    esac
    output_height=12
    if [ "$rows" -gt 0 ] && [ "$rows" -lt 14 ]; then
        output_height=$((rows - 2))
        if [ "$output_height" -lt 5 ]; then output_height=-1; fi
    fi
    (
        set -e
        printf '\n'
        (manage_helper) </dev/null &
        worker=$!
        status=0
        wait "$worker" || status=$?
        if [ "$status" -ne 0 ]; then
            echo "$operation failed (exit $status)."
        fi
        echo "$status" > "$work/status"
    ) 2>&1 | show_dialog --no-shadow --title 'Output' --programbox "$output_height" "$output_width" >/dev/tty 2>&1
    status=$(cat "$work/status")
    [ "$status" -eq 0 ] || exit "$status"
done
