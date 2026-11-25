"""Unpacking `git archive` trees safely: links to absolute paths or outside the tree are skipped,
never followed and never fatal (Python 3.14's default tar filter raised on the first one)."""

import subprocess
import tarfile

import pytest

from deixon_engine.gitexport import extract_tree
from deixon_engine.guard import hook, jit
from deixon_engine.review.diff import review_git


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    (r / "pkg").mkdir(parents=True)
    (r / "pkg" / "__init__.py").write_text("")
    (r / "pkg" / "a.py").write_text("x = 1\n")
    (r / "pkg" / "abs_link.py").symlink_to("/etc/hosts")            # outside, absolute
    (r / "pkg" / "out_link.py").symlink_to("../../outside.py")      # outside, relative
    (r / "pkg" / "in_link.py").symlink_to("a.py")                   # inside: kept
    git = ["git", "-C", str(r), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(["git", "init", "-q", str(r)], check=True)
    subprocess.run(git + ["add", "-A"], check=True)
    subprocess.run(git + ["commit", "-qm", "init"], check=True)
    return r


def _archive(repo, *paths):
    return subprocess.run(["git", "-C", str(repo), "archive", "HEAD", *(["--", *paths] if paths else [])],
                          capture_output=True, check=True).stdout


def test_unsafe_links_are_skipped_and_the_rest_is_unpacked(repo, tmp_path):
    dst = tmp_path / "out"
    skipped = extract_tree(_archive(repo), dst)
    assert sorted(skipped) == ["pkg/abs_link.py", "pkg/out_link.py"]
    assert sorted(p.name for p in (dst / "pkg").iterdir()) == ["__init__.py", "a.py", "in_link.py"]
    assert (dst / "pkg" / "in_link.py").read_text() == "x = 1\n"


def test_control_the_plain_data_filter_still_refuses_these_links(repo, tmp_path):
    """Why the helper exists: the data filter alone aborts on the first unsafe link."""
    import io
    with tarfile.open(fileobj=io.BytesIO(_archive(repo))) as tf, pytest.raises(tarfile.FilterError):
        tf.extractall(tmp_path / "out", filter="data")


def test_guard_exports_survive_a_tree_with_unsafe_links(repo, tmp_path):
    jit._export(str(repo), "HEAD", tmp_path / "jit")
    assert (tmp_path / "jit" / "pkg" / "a.py").is_file() and not (tmp_path / "jit" / "pkg" / "abs_link.py").exists()
    hook._export(str(repo), "HEAD", ["pkg"], tmp_path / "hook")
    assert (tmp_path / "hook" / "pkg" / "a.py").is_file() and not (tmp_path / "hook" / "pkg" / "out_link.py").exists()


def test_review_of_commits_is_not_aborted_by_an_unsafe_link(repo):
    out = review_git(repo, "HEAD", "HEAD", service="pkg")       # with the plain data filter this raised
    assert out["base"].endswith("@HEAD") and out["head"].endswith("@HEAD")
