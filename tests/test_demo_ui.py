"""Run the network-free browser handler fixtures in the ordinary regression suite."""
from pathlib import Path
import shutil
import subprocess
import unittest


class DemoUIRegressionTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node.js is required for frontend fixture tests")
    def test_browser_handler_fixtures(self):
        root = Path(__file__).resolve().parents[1]
        result = subprocess.run(
            ["node", "--test", str(root / "tests" / "test_demo_ui.cjs")],
            capture_output=True,
            text=True,
            cwd=root,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
