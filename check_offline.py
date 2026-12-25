"""Run the package tests, plus upstream tests when installed in a checkout."""
from pathlib import Path
import os
import sys
import unittest

def offline(event, args):
    if event in {"socket.connect", "socket.getaddrinfo", "socket.bind", "socket.sendto"}:
        raise AssertionError("Network forbidden during offline checks")


if __name__ == "__main__":
    os.chdir(Path(__file__).parent)
    sys.addaudithook(offline)
    names = ["tests.test_registry"]
    if Path("test_bot.py").exists() and Path("baseline.json").exists():
        names.insert(0, "test_bot")
    suite = unittest.defaultTestLoader.loadTestsFromNames(names)
    outcome = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(not outcome.wasSuccessful())
