import contextlib
import io
import os
import tempfile
import unittest

from dialplan_sim.cli import main

DIALPLAN = """
[internal]
exten => 1000,1,Answer()
 same => n,NoOp(caller ${CALLERID(num)})
 same => n,Hangup()
exten => 1000,1,NoOp(duplicate)
"""


class TestCli(unittest.TestCase):
    def setUp(self):
        handle = tempfile.NamedTemporaryFile(
            "w", suffix=".conf", delete=False, encoding="utf-8"
        )
        handle.write(DIALPLAN)
        handle.close()
        self.path = handle.name
        self.addCleanup(os.unlink, self.path)

    def run_cli(self, argv):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), \
                contextlib.redirect_stderr(stderr):
            code = main(argv)
        return code, stdout.getvalue(), stderr.getvalue()

    def test_dial_with_var(self):
        code, out, err = self.run_cli(
            [self.path, "--context", "internal", "--dial", "1000",
             "--var", "CALLERID(num)=2000"]
        )
        self.assertEqual(code, 0)
        self.assertIn("matched [internal] 1000", out)
        self.assertIn("NoOp(caller 2000)", out)
        self.assertIn("Result: hungup", out)
        self.assertIn("duplicate priority", err)

    def test_no_match_exit_code(self):
        code, out, _ = self.run_cli([self.path, "--dial", "9999"])
        self.assertEqual(code, 1)
        self.assertIn("no match", out)

    def test_list_contexts(self):
        code, out, _ = self.run_cli([self.path, "--list-contexts"])
        self.assertEqual(code, 0)
        self.assertIn("[internal]", out)
        self.assertIn("1000", out)

    def test_missing_file_and_bad_var(self):
        code, _, err = self.run_cli(["/nonexistent/extensions.conf",
                                     "--dial", "1000"])
        self.assertEqual(code, 1)
        self.assertIn("no such file", err)
        code, _, err = self.run_cli([self.path, "--dial", "1000",
                                     "--var", "NOEQUALS"])
        self.assertEqual(code, 1)
        self.assertIn("K=V", err)


if __name__ == "__main__":
    unittest.main()
