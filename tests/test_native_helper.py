"""Host integration tests: python3 -m unittest discover -s tests -v (C compiler required)."""
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]
SUCCESS = {"auth_result": "AUTH_RESULT_SUCCESS", "errors": [], "failed_attempts": 0}


class NativeHelperTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = tempfile.TemporaryDirectory()
        cls.binary = Path(cls.build.name) / 'fingerprint'
        subprocess.run(['cc', '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror',
                        '-DFINGERPRINT_DEADLINE_MS=1200',
                        '-DFINGERPRINT_INSTALLER_URL="http://127.0.0.1:8000/"',
                        str(ROOT / 'termux/fingerprint.c'), '-o', str(cls.binary)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.build.cleanup()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.env = dict(os.environ, PATH=f"{self.root}:{os.environ['PATH']}", TEST_ROOT=str(self.root))
        for key in ('SSH_CLIENT', 'SSH_TTY'):
            self.env.pop(key, None)
        am = self.root / 'am'
        am.write_text(f'''#!{sys.executable}
import json, os, socket, struct, sys, time
from pathlib import Path
root = Path(os.environ['TEST_ROOT'])
(root / 'args').write_text(json.dumps(sys.argv[1:]))
(root / 'pid').write_text(str(os.getpid()))
mode = os.environ.get('TEST_MODE', '')
if mode == 'launch_failure': sys.exit(1)
if mode == 'stalled_launch': time.sleep(10); sys.exit(0)
if mode == 'silent': sys.exit(0)
port = int(sys.argv[sys.argv.index('port') + 1])
token = sys.argv[sys.argv.index('token') + 1].encode('ascii')
body = (root / 'response').read_bytes()
status = int(os.environ.get('TEST_STATUS', '0'))
if mode == 'wrong_token': token = b'0' * 32
header = b'TFP1' + token + bytes([status]) + struct.pack('!I', len(body))
if mode == 'bad_magic': header = b'NOPE' + header[4:]
if mode == 'oversize': header = header[:37] + struct.pack('!I', 65537)
if mode == 'empty': header = header[:37] + struct.pack('!I', 0)
if mode == 'truncated': body = body[:-1]
with socket.create_connection(('127.0.0.1', port), timeout=1) as connection:
    if mode == 'legacy':
        connection.sendall(body)
    elif mode == 'fragmented':
        for byte in header + body:
            connection.sendall(bytes([byte]))
            time.sleep(0.001)
    elif mode == 'partial_timeout':
        connection.sendall(header[:10])
        time.sleep(10)
    elif mode == 'open_timeout':
        connection.sendall(header + body)
        time.sleep(10)
    else:
        connection.sendall(header + body + (b'x' if mode == 'trailing' else b''))
''')
        am.chmod(0o755)

    def run_helper(self, payload=SUCCESS, mode='', status=0, args=()):
        (self.root / 'response').write_text(json.dumps(payload, ensure_ascii=False))
        env = dict(self.env, TEST_MODE=mode, TEST_STATUS=str(status))
        result = subprocess.run([str(self.binary), *args], env=env,
                                capture_output=True, text=True, timeout=4)
        if (self.root / 'args').exists():
            launched = json.loads((self.root / 'args').read_text())
            port = int(launched[launched.index('port') + 1])
            with socket.socket() as probe:
                self.assertNotEqual(probe.connect_ex(('127.0.0.1', port)), 0, 'listener leaked')
        return result

    def test_update_uses_configured_installer(self):
        curl = self.root / 'curl'
        curl.write_text('#!/bin/sh\n[ "$3" = "http://127.0.0.1:8000/" ] || exit 1\necho "echo local-installer"\n')
        curl.chmod(0o755)
        result = self.run_helper(args=('--update',))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'local-installer\n')

    def test_success_and_stdout_contract(self):
        result = self.run_helper()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), SUCCESS)
        self.assertEqual(result.stderr, '')

    def test_silent_returns_only_status(self):
        for flag in ('-S', '--silent'):
            for mode, status in (('', 0), ('', 1), ('launch_failure', 1), ('truncated', 1)):
                with self.subTest(flag=flag, mode=mode, status=status):
                    payload = SUCCESS if not status else {'auth_result': 'AUTH_RESULT_FAILURE'}
                    result = self.run_helper(payload, mode=mode, status=status, args=(flag,))
                    self.assertEqual((result.returncode, result.stdout, result.stderr), (status, '', ''))

    def test_failure_keeps_json(self):
        payload = {"auth_result": "AUTH_RESULT_FAILURE", "errors": ["ERROR_CANCEL"], "failed_attempts": 2}
        result = self.run_helper(payload, status=1)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout), payload)

    def test_fragmented_utf8_response(self):
        payload = dict(SUCCESS, text='Отпечаток')
        result = self.run_helper(payload, mode='fragmented')
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout), payload)

    def test_rejects_invalid_frames(self):
        for mode in ('wrong_token', 'bad_magic', 'oversize', 'empty', 'truncated', 'trailing', 'legacy'):
            with self.subTest(mode=mode):
                result = self.run_helper(mode=mode)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, '')
        result = self.run_helper(status=2)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, '')

    def test_launch_failure_is_immediate(self):
        started = time.monotonic()
        result = self.run_helper(mode='launch_failure')
        self.assertEqual(result.returncode, 1)
        self.assertIn('could not launch', result.stderr)
        self.assertLess(time.monotonic() - started, 0.6)

    def test_missing_am_is_immediate(self):
        (self.root / 'am').unlink()
        self.env['PATH'] = str(self.root)
        self.assertEqual(self.run_helper().returncode, 1)

    def test_deadline_covers_launch_accept_and_complete_message(self):
        for mode in ('silent', 'stalled_launch', 'partial_timeout', 'open_timeout'):
            with self.subTest(mode=mode):
                started = time.monotonic()
                result = self.run_helper(mode=mode)
                elapsed = time.monotonic() - started
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, '')
                self.assertGreaterEqual(elapsed, 1.0)
                self.assertLess(elapsed, 2.0)
                pid = int((self.root / 'pid').read_text())
                with self.assertRaises(ProcessLookupError): os.kill(pid, 0)

    def test_title_and_description_are_literal_arguments(self):
        title = 'SSH $(touch injected); "host"'
        description = 'Разрешить подпись?'
        result = self.run_helper(args=('-t', title, '-d', description, '-sSubtitle', '-c', 'Отмена'))
        self.assertEqual(result.returncode, 0)
        args = json.loads((self.root / 'args').read_text())
        self.assertEqual(args[args.index('title') + 1], title)
        self.assertEqual(args[args.index('description') + 1], description)
        self.assertEqual(args[args.index('subtitle') + 1], 'Subtitle')
        self.assertEqual(args[args.index('cancel') + 1], 'Отмена')

    def test_remote_sessions_do_not_launch_app(self):
        for key in ('SSH_CLIENT', 'SSH_TTY'):
            self.env[key] = 'remote'
            self.assertEqual(self.run_helper().returncode, 1)
            self.assertFalse((self.root / 'args').exists())
            del self.env[key]

    def test_explicit_ssh_request_uses_biometric_result(self):
        self.env.update(SSH_CLIENT='remote', SSH_TTY='/dev/pts/1')
        args = ('-t', 'SSH', '--allow-ssh')
        self.assertEqual(self.run_helper(args=args).returncode, 0)
        denied = {"auth_result": "AUTH_RESULT_FAILURE"}
        result = self.run_helper(denied, status=1, args=args)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout), denied)

    def test_cli_options(self):
        self.assertEqual(self.run_helper(args=('--version',)).returncode, 0)
        help_text = self.run_helper(args=('--help',)).stdout
        self.assertEqual(self.run_helper(args=('-h',)).stdout, help_text)
        for option in ('--allow-ssh', '--update', '--version', '--help', '-u', '-t', '-s', '-d', '-c'):
            self.assertIn(option, help_text)
        for args in (('-t',), ('-d',), ('--unknown',)):
            self.assertEqual(self.run_helper(args=args).returncode, 1)
        self.assertFalse((self.root / 'args').exists())

    def test_conflicting_modes_have_no_side_effects(self):
        for args in (('-u', '-V'), ('--help', '--update'), ('-V', '-h'),
                     ('-au',), ('--update', '--title=X'), ('--subtitle', 'X', '-h'),
                     ('--help', 'extra'), ('--cancel',)):
            with self.subTest(args=args):
                result = self.run_helper(args=args)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, '')
                self.assertIn('--help', result.stderr)
        self.assertFalse((self.root / 'args').exists())

    def test_long_prompt_options_with_short_ssh_override(self):
        self.env['SSH_TTY'] = 'remote'
        result = self.run_helper(args=('-a', '--title=T', '--subtitle=S', '--description=D', '--cancel=C'))
        self.assertEqual(result.returncode, 0)
        args = json.loads((self.root / 'args').read_text())
        for key, value in zip(('title', 'subtitle', 'description', 'cancel'), 'TSDC'):
            self.assertEqual(args[args.index(key) + 1], value)
        self.assertEqual(self.run_helper(args=('-V',)).stdout, self.run_helper(args=('--version',)).stdout)

    def test_signal_closes_listener_and_stops_launcher(self):
        (self.root / 'response').write_text(json.dumps(SUCCESS))
        env = dict(self.env, TEST_MODE='stalled_launch')
        process = subprocess.Popen([str(self.binary)], env=env,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            deadline = time.monotonic() + 2
            while not (self.root / 'pid').exists():
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.01)
            pid = int((self.root / 'pid').read_text())
            process.send_signal(signal.SIGTERM)
            process.communicate(timeout=2)
            self.assertEqual(process.returncode, 1)
            with self.assertRaises(ProcessLookupError): os.kill(pid, 0)
            args = json.loads((self.root / 'args').read_text())
            port = int(args[args.index('port') + 1])
            with socket.socket() as probe:
                self.assertNotEqual(probe.connect_ex(('127.0.0.1', port)), 0)
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()


if __name__ == '__main__':
    unittest.main()
