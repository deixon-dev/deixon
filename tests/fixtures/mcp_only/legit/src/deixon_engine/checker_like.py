"""A command line inside a string is not a command line: this text is passed to ``python -c``.

The supervisor below reads ``sys.argv`` in the child process it starts, never here.
"""
import subprocess
import sys

SUPERVISOR = '''
import sys
print(sys.argv)
'''


def run(command):
    return subprocess.call([sys.executable, "-c", SUPERVISOR, command])
