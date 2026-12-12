"""The driver key tooling: allowlisted, so a parser and a guard here are intended."""
import argparse


def main():
    ap = argparse.ArgumentParser(prog="deixon-driver")
    return ap.parse_args()


if __name__ == "__main__":
    raise SystemExit(main())
