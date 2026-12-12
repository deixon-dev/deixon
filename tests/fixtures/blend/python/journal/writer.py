"""The writer the instruction half is about."""

from pathlib import Path


class Writer:
    def __init__(self, root=None, archive=None):
        if root is None:
            raise ValueError("The root option must be provided")
        self.root = root
        self.archive = archive

    def append(self, name, body):
        target = Path(self.root) / name
        if not str(target).startswith(str(self.root)):
            raise PermissionError("refusing to write outside the anchored root")
        target.write_text(body)

    def rotate(self, name):
        Path(self.archive).rename(name)


def main():
    return Writer(root="/tmp/journal")
