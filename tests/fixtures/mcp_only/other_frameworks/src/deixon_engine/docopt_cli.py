"""A docopt command: the usage string is the parser."""
import docopt

USAGE = "tool [--help]"


def main():
    return docopt.docopt(USAGE)
