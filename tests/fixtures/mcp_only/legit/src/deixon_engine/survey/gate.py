"""Pre-push hook plumbing: allowlisted."""
import argparse


def main():
    ap = argparse.ArgumentParser()
    return ap.parse_args()


if __name__ == "__main__":
    raise SystemExit(main())
