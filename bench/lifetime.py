import ctypes
import signal
import sys

PR_SET_PDEATHSIG = 1


def die_with_parent(signum=signal.SIGTERM):
    if sys.platform == "linux":
        ctypes.CDLL(None).prctl(PR_SET_PDEATHSIG, int(signum))
