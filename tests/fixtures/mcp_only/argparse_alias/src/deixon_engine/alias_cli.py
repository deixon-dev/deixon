"""The parser reached through an alias.

The text scan wants the dotted spelling of the parser's name; this module imports the
module under another name and never writes ``argparse.`` in front of a call. It has no
``__main__`` guard to find either.
"""
import argparse as ap


def parser():
    return ap.ArgumentParser(prog="alias-cli")
