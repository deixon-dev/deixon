"""The server's entry, given a shell command line of its own.

Rule 11's one way in becomes two: the same module starts the server and parses arguments.
"""
import argparse

from .server import main


def _options():
    return argparse.ArgumentParser(prog="deixon-mcp").parse_args()


main()
