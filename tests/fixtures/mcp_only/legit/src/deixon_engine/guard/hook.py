"""A git-invoked hook: allowlisted."""
import argparse


def main():
    ap = argparse.ArgumentParser(prog="python3 -m deixon_engine.guard.hook")
    return ap.parse_args()


if __name__ == "__main__":
    raise SystemExit(main())
