import os
import signal
import subprocess
import sys
import time
import unittest
import unittest.mock
from pathlib import Path

BENCH = str(Path(__file__).resolve().parent)
PARENT = f"""
import subprocess, sys, time
sys.path.insert(0, {BENCH!r})
import lifetime
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], preexec_fn=lifetime.die_with_parent)
print(child.pid, flush=True)
time.sleep(60)
"""


def _alive(pid):
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except (FileNotFoundError, ProcessLookupError):
        return False
    return state != "Z"


class AliveTest(unittest.TestCase):
    def test_process_that_exits_while_its_stat_is_read_is_not_alive(self):
        with unittest.mock.patch.object(Path, "read_text", side_effect=ProcessLookupError(3, "No such process")):
            self.assertFalse(_alive(os.getpid()))

    def test_running_process_is_alive(self):
        self.assertTrue(_alive(os.getpid()))


@unittest.skipUnless(sys.platform == "linux", "parent death signal is a Linux feature")
class DieWithParentTest(unittest.TestCase):
    def test_child_ends_when_its_parent_is_killed_without_cleanup(self):
        parent = subprocess.Popen([sys.executable, "-c", PARENT], stdout=subprocess.PIPE, text=True)
        child = int(parent.stdout.readline())
        self.addCleanup(lambda: _alive(child) and os.kill(child, signal.SIGKILL))
        self.assertTrue(_alive(child))
        parent.kill()
        parent.wait()
        deadline = time.monotonic() + 5
        while _alive(child) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertFalse(_alive(child))


if __name__ == "__main__":
    unittest.main()
