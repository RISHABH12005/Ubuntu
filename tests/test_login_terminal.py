"""Ensure the welcome message is visible only in an interactive Codespaces terminal."""
import errno
import os
from pathlib import Path
import pty
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / ".devcontainer" / "desktop-login"


class TerminalLoginTests(unittest.TestCase):
    def test_private_terminal_only(self):
        with tempfile.TemporaryDirectory() as home:
            root = Path(home)
            (root / ".vnc").mkdir()
            auth = root / ".vnc/websockify-auth"
            auth.write_text("Abc123:DeF456\n")
            auth.chmod(0o600)
            curl = root / "curl"
            curl.write_text("#!/bin/sh\nexit 0\n")
            curl.chmod(0o700)
            env = dict(os.environ, HOME=home, CODESPACES="true", TERM_PROGRAM="vscode",
                       CODESPACE_NAME="demo-space", PATH=home + ":" + os.environ["PATH"])
            for key in ("CI", "GITHUB_ACTIONS"):
                env.pop(key, None)

            def interactive(e):
                master, slave = pty.openpty()
                process = subprocess.Popen(["bash", str(SCRIPT)], env=e, stdin=slave,
                                           stdout=slave, stderr=slave)
                os.close(slave)
                output = b""
                try:
                    while True:
                        try:
                            chunk = os.read(master, 4096)
                            if not chunk:
                                break
                            output += chunk
                        except OSError as exc:
                            if exc.errno != errno.EIO:
                                raise
                            break
                finally:
                    os.close(master)
                    self.assertEqual(process.wait(timeout=5), 0)
                return output

            visible = interactive(env)
            self.assertIn(b"Username: Abc123", visible)
            self.assertIn(b"Password: DeF456", visible)
            self.assertIn(b"demo-space-6080.app.github.dev", visible)
            self.assertEqual(subprocess.check_output(["bash", str(SCRIPT)], env=env), b"")
            self.assertEqual(interactive(dict(env, CI="true")), b"")
            self.assertEqual(interactive(dict(env, GITHUB_ACTIONS="true")), b"")
            self.assertEqual(interactive(dict(env, CODESPACES="false")), b"")
            self.assertEqual(interactive(dict(env, TERM_PROGRAM="other")), b"")


if __name__ == "__main__":
    unittest.main()
