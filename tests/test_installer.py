"""Installer tests use a pseudo-terminal and simulated Termux commands."""
import fcntl
import os
from pathlib import Path
import pty
import subprocess
import tempfile
import termios
import unittest


INSTALLER = Path(__file__).resolve().parents[1] / 'termux/install.sh'


class InstallerTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.home = self.root / 'home'
        self.home.mkdir()
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.env = dict(os.environ, HOME=str(self.home), PREFIX='/data/data/com.termux/files/usr',
                        PATH=f"{self.bin}:{os.environ['PATH']}")
        for key in ('SSH_CLIENT', 'SSH_TTY'):
            self.env.pop(key, None)
        self.script('pkg', 'exit 99\n')
        self.script('dpkg-query', '[ -f "$HOME/installed" ] && echo "installed 3.1.0"')
        self.env['TEST_DIALOG_LOG'] = str(self.root / 'dialog-output')
        self.script('dialog', '''case " $* " in
            *" --extra-button "*) read -r answer; case "$answer" in upgrade) exit 0;; uninstall) exit 3;; exit) exit 1;; *) exit 2;; esac;;
            *" --yesno "*) read -r answer; [ "$answer" = y ];;
            *" --programbox "*) cat > "$TEST_DIALOG_LOG";;
            *) exit 2;;
        esac''')
        self.env['TEST_ARCH'] = 'x86_64'
        self.script('curl', '''[ "$2" = "https://tfp.hexed.pw/packages/termux-fingerprint-helper.deb" ] || exit 1
echo downloaded > "$4"''')
        self.script('dpkg-deb', 'case "$3" in Package) echo termux-fingerprint-helper;; Architecture) echo all;; esac')
        self.script('dpkg', '''case "$1" in
            --print-architecture) echo "$TEST_ARCH";;
            -i) test "$(cat "$2")" = downloaded && touch "$HOME/installed";;
            *) exit 1;;
        esac''')

    def script(self, name, body):
        path = self.bin / name
        path.write_text('#!/bin/sh\n' + body)
        path.chmod(0o755)

    def run_installer(self, answer='y\nexit', *args):
        master, slave = pty.openpty()

        def setup_terminal():
            os.setsid()
            fcntl.ioctl(slave, termios.TIOCSCTTY, 0)

        try:
            process = subprocess.Popen(['sh', str(INSTALLER)] + list(args), env=self.env, stdin=slave,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       preexec_fn=setup_terminal)
            os.write(master, (answer + '\n').encode())
            try:
                out, err = process.communicate(timeout=5)
                log = self.root / 'dialog-output'
                return process.returncode, log.read_text() if log.exists() else out.decode(), err.decode()
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate()
        finally:
            os.close(master)
            os.close(slave)

    def test_uses_userspace_architecture(self):
        for arch in ('aarch64', 'arm', 'x86_64', 'i686'):
            with self.subTest(arch=arch):
                self.env['TEST_ARCH'] = arch
                self.assertEqual(self.run_installer()[0], 0)
                (self.home / 'installed').unlink()

    def test_decline_skips_install(self):
        self.assertEqual(self.run_installer('n')[0], 0)
        self.assertFalse((self.home / 'installed').exists())

    def test_wrong_package_architecture(self):
        self.script('dpkg-deb', 'case "$3" in Package) echo termux-fingerprint-helper;; Architecture) echo arm;; esac')
        self.assertNotEqual(self.run_installer()[0], 0)
        self.assertFalse((self.home / 'installed').exists())

    def test_rejects_apk_argument(self):
        self.assertNotEqual(self.run_installer('y', 'base.apk')[0], 0)
        self.assertFalse((self.home / 'installed').exists())

    def test_installed_package_menu(self):
        self.env['PREFIX'] = '/data/data/com.termux/files/usr'
        self.script('dpkg-query', '[ ! -f "$HOME/removed" ] && echo "installed 3.1.0"')
        self.script('dpkg-deb', 'case "$3" in Package) echo termux-fingerprint-helper;; Architecture) echo all;; Version) echo 3.1.0;; esac')
        self.script('dpkg', f'''case "$1" in
            --print-architecture) echo x86_64;;
            --compare-versions) exit 1;;
            -r) touch "$HOME/removed"; echo "$1 $2" >> "{self.root}/actions";;
            -i) echo "$1 $2" >> "{self.root}/actions";;
            *) exit 2;;
        esac''')
        self.script('curl', f'touch "{self.root}/download"; echo downloaded > "$4"')
        self.assertEqual(self.run_installer('exit')[0], 0)
        self.assertFalse((self.root / 'actions').exists())
        status, output, _ = self.run_installer('uninstall\nn')
        self.assertEqual(status, 0)
        self.assertTrue(output.startswith('\n'))
        self.assertEqual((self.root / 'actions').read_text(), '-r termux-fingerprint-helper\n')
        self.assertFalse((self.root / 'download').exists())
        (self.home / 'removed').unlink()
        self.assertEqual(self.run_installer('upgrade\nexit')[0], 0)
        self.assertTrue((self.root / 'download').exists())
        self.assertIn('-i ', (self.root / 'actions').read_text())

    def test_interactive_ssh_session_can_install(self):
        self.env.update(SSH_TTY='/dev/pts/1', SSH_CLIENT='192.0.2.1 1234 22')
        self.assertEqual(self.run_installer()[0], 0)
        self.assertTrue((self.home / 'installed').is_file())


if __name__ == '__main__':
    unittest.main()
