import os
import tempfile
import unittest
from pathlib import Path

from app.utils.command import run_command


class CommandRunnerTest(unittest.TestCase):
    def test_binary_stdin_file_is_streamed_to_process(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "input.bin"
            source.write_bytes(b"cloudforge-stream-test")
            result = run_command(
                [os.sys.executable, "-c", "import sys; print(len(sys.stdin.buffer.read()))"],
                stdin_path=source,
            )
            self.assertTrue(result["ok"], result["stderr"])
            self.assertEqual(result["stdout"].strip(), "22")

    @unittest.skipUnless(os.name == "nt", "Windows command-wrapper behavior")
    def test_windows_cmd_wrapper_is_executable(self):
        result = run_command(["checkov", "--version"], timeout=60)
        self.assertTrue(result["ok"], result["stderr"] or result["stdout"])
        self.assertNotIn("WinError 2", result["stderr"])


if __name__ == "__main__":
    unittest.main()
