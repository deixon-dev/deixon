"""The parser imported by name: the word ``argparse`` appears once, in an import line."""
from argparse import ArgumentParser


def parser():
    return ArgumentParser(prog="from-import-cli")
