"""The break-verification rows for the post-commit installer's promise: it keeps the blocks it did not write.

The shape this answers was measured in a repository whose ``post-commit`` carried the guard and, above it, three
hand-maintained lines that print a review reminder. The installer read the file, saw its own marker in it, and wrote
the file out again from its own text -- so the reminder was gone, silently, on a re-install. A worker put it back by
hand; a second install took it away again.

The second shape is the same defect through the marker: a hand reminder whose own comment line opens with the marker
*text* was taken for the start of the guard block, and everything from it to the next bare ``exit 0`` -- the guard's
own -- was cut, the comment and the echoes under it with it. Ownership turned on the same substring, so a file that
only began that way counted as the installer's. The block is recognised by the lines it writes now, and the three
refusals that came with that fix are rows here too: a hook that cannot be read, a CRLF hook's bytes, and a hook under
whose own ``exit`` the block would never run.

The rows below are the ways these promises can be removed again: the whole-file rewrite coming back, the block landing
under a line that ends the shell (installed, and never run), the old block left behind beside the new one,
``uninstall`` deleting the file and the blocks in it, the marker text taken for the identity, ownership decided by that
substring, a read that raises instead of refusing, a read that re-encodes the file's line endings, the stranding
line not looked for, and the block written in the hook's own ending rather than LF. Each row is a textual patch over
``deixon_engine.guard.hook``, and ``tests/test_guard_hook.py`` drives them over this module's own fixtures, so the table
cannot rot back into prose (the same shape, and the same harness, as ``guard_budget_mutations.py``: one module under
test, one way of measuring a patch over it).

The harness is imported from ``guard_budget_mutations`` for that reason -- ``Mutation``, ``measure(_all)`` and
``render`` are about a textual patch and a probe that must pass on the shipped source and fail on the patched one,
which is exactly what a row here needs.
"""

from __future__ import annotations

import itertools
import os
import re
import subprocess
import sys
from pathlib import Path

from guard_budget_mutations import Mutation, measure_all, render  # noqa: F401  (the test drives them)

FOREIGN_MARK = "# plant: review reminder"     # the planted block's own marker, so a test can name it
FOREIGN = (FOREIGN_MARK + ": prints only, never blocks.\n"
           'python3 -B "$(git rev-parse --show-toplevel)"/tools/review/after_commit.py 2>/dev/null \\\n'
           '  || echo "review: the reminder did not run. Treat this commit as NEEDING REVIEW BEFORE PUSH." ; true\n')

# a hand-maintained block whose own comment line opens with the marker text, and nothing that looks like the guard
# under it: the shape that was cut, and the shape that was mistaken for an owned hook
HAND = ("# deixon advisory guard: see the user manual, section hooks.\n"
        "echo reminder-a\n"
        "echo reminder-b\n")

# the assertion's own reading of the shell, not the module's: a line here ends the hook, and nothing under it runs
ENDS_THE_HOOK = re.compile(r"^(exit|exec)(\s|$)")

PRESERVE_TEST = "test_a_block_the_installer_did_not_write_survives_a_reinstall"
STRANDED_TEST = "test_the_guard_lands_above_a_hook_that_ends_in_exit"
UNINSTALL_TEST = "test_uninstall_takes_out_the_guard_and_leaves_the_other_block"
HAND_TEST = "test_a_comment_that_only_begins_with_the_marker_is_kept_whole"
OWNED_TEST = "test_a_file_that_only_begins_like_the_marker_is_not_the_installers"
UNREADABLE_TEST = "test_an_unreadable_hook_is_refused_not_raised"
CRLF_TEST = "test_a_crlf_hook_keeps_its_bytes"
REFUSE_STRANDED_TEST = "test_install_refuses_a_hook_that_would_strand_the_block"

_SERIAL = itertools.count()


# ------------------------------------------------------------------------------------- the shared fixtures

def hook_repo(root: Path) -> Path:
    """A repository with a first commit, which is all the installer needs: git's hooks directory, and nothing in it.
    A fresh one per call, because a probe writes the hook file it measures."""
    from test_guard_hook import ENV

    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    repo = root / f"r{next(_SERIAL)}"
    repo.mkdir()
    (repo / "base.txt").write_text("x")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "base"], check=True, env={**ENV})
    return repo


def plant(path: Path) -> None:
    """Put a block this installer did not write under the shebang, above the guard block: what a hand-maintained
    reminder looks like in a hook the installer already wrote."""
    text = path.read_text()
    assert "#!/bin/sh\n" in text, "the installer wrote no shebang, so there is nowhere to plant the block"
    path.write_text(text.replace("#!/bin/sh\n", "#!/bin/sh\n" + FOREIGN, 1))


def hand(path: Path, block: str = HAND) -> None:
    """The same, for the hand block whose own comment opens with the marker text."""
    text = path.read_text()
    assert "#!/bin/sh\n" in text, "the installer wrote no shebang, so there is nowhere to plant the block"
    path.write_text(text.replace("#!/bin/sh\n", "#!/bin/sh\n" + block, 1))


def under_an_exit(path: Path, repo: Path, module) -> None:
    """The same hook the other way round: the planted block, then a line of the file's own that ends the shell, and
    the guard block under it. Re-installing must lift the guard above that line, or it is installed and never runs.
    The block the installer wrote stays in the file, so the file is still one it may rewrite."""
    block = module.guard_block(str(Path(repo).resolve()), "pkg", "golden.json", sys.executable)
    path.write_text("#!/bin/sh\n" + FOREIGN + "exit 0\n" + block)


def past_an_exit(path: Path, repo: Path, module) -> str:
    """A hook whose own ``exit 0`` has commands of the hook's under it: there is no place for the block where it
    would run, so the install is refused and the file left exactly as it is. Returned, so a probe can compare."""
    block = module.guard_block(str(Path(repo).resolve()), "pkg", "golden.json", sys.executable)
    text = "#!/bin/sh\n" + FOREIGN + "exit 0\necho after the exit\n" + block
    path.write_text(text)
    return text


def _refused(module, call, *matches) -> str:
    """``call`` refused the way the installer refuses -- a ``HookRefused`` naming what it would not do -- or this is
    an ``AssertionError``. Any other exception is an ``AssertionError`` too: an error escaping the installer is the
    defect the row measures, not a bite of it."""
    try:
        call()
    except module.HookRefused as e:
        for match in matches:
            assert match in str(e), f"the refusal does not say {match!r}: {e}"
        return str(e)
    except OSError as e:
        raise AssertionError(f"{type(e).__name__} escaped the installer instead of a refusal: {e}") from None
    raise AssertionError("the installer did not refuse, so what it wrote is somebody else's to find")


# ------------------------------------------------------------------------------------- the assertions, shared

def one_block(module, repo: Path, text: str, where: str, budget: int) -> None:
    """What every case claims: the planted block is there whole and once, the guard block is the one the installer
    writes and there is exactly one of it, and the guard has not been stranded under a terminator."""
    assert FOREIGN in text, f"{where}: the block the installer did not write is gone, or no longer in one piece"
    assert text.count(FOREIGN) == 1, f"{where}: the block came through twice, or in pieces"
    block = module.guard_block(str(Path(repo).resolve()), "pkg", "golden.json", sys.executable, budget=budget)
    assert text.count(block) == 1, f"{where}: the guard block is not the one the installer writes, or not there once"
    assert text.count(module.MARKER) == 1, f"{where}: a stale guard block was left behind beside the new one"
    above = text[:text.index(block)]
    stranded = [line.strip() for line in above.splitlines() if ENDS_THE_HOOK.match(line.strip())]
    assert not stranded, (f"{where}: the guard sits under {stranded[0]!r}, which ends the shell, so it is installed "
                          f"and never runs")
    assert text.startswith("#!/bin/sh\n"), f"{where}: the file no longer starts with its shebang"
    assert text.rstrip().endswith("exit 0"), f"{where}: the file no longer ends in the guard's exit"
    assert "</dev/null" in text and text.count(" &\n") == 1, f"{where}: the guard is no longer one detached spawn"


# ------------------------------------------------------------------------------------- the rows and their probes

def probe_install_keeps_the_block(module, fixtures: dict) -> None:
    """Test 1's assertions against whichever module is handed in, over the two shapes a hook can take: the reminder
    above the guard (the one measured in the wild), and a hook whose own last command ends the shell."""
    repo = hook_repo(fixtures["root"])
    path = module.install(str(repo), "pkg", "golden.json")
    plant(path)
    assert FOREIGN in path.read_text(), "the planted block is not in the hook before the re-install"
    text = module.install(str(repo), "pkg", "golden.json", budget=45).read_text()
    one_block(module, repo, text, "above the guard", 45)
    assert "--budget 45" in text and "--budget 1800" not in text, \
        "the block an earlier install wrote is still in the file"

    repo = hook_repo(fixtures["root"])
    path = module.install(str(repo), "pkg", "golden.json")
    under_an_exit(path, repo, module)
    text = module.install(str(repo), "pkg", "golden.json", budget=45).read_text()
    one_block(module, repo, text, "under the hook's own exit", 45)


def probe_uninstall_keeps_the_block(module, fixtures: dict) -> None:
    """``uninstall`` is the same deletion one function down: the guard block goes, and what the file carried
    besides it stays."""
    repo = hook_repo(fixtures["root"])
    path = module.install(str(repo), "pkg", "golden.json")
    plant(path)
    assert module.uninstall(str(repo)) is True
    assert path.exists(), "uninstall deleted the file, and the block it did not write with it"
    text = path.read_text()
    assert module.MARKER not in text, "the guard block is still in the hook"
    assert FOREIGN in text, "uninstall deleted the block it did not write"


def probe_the_hand_comment_is_kept(module, fixtures: dict) -> None:
    """A marker-prefixed line that is not the installer's block, and everything under it, survives a re-install whole
    -- and a re-install with nothing changed is the same bytes again."""
    repo = hook_repo(fixtures["root"])
    path = module.install(str(repo), "pkg", "golden.json")
    hand(path)
    text = module.install(str(repo), "pkg", "golden.json").read_text()
    block = module.guard_block(str(Path(repo).resolve()), "pkg", "golden.json", sys.executable)
    assert HAND in text, "the re-install cut a comment, and the echoes under it, for opening with the marker text"
    assert text.count(block) == 1, "the guard block is not the one the installer writes, or not there once"
    assert text.count(module.MARKER) == 2, "the file no longer holds the hand comment and one guard marker line"
    assert module.install(str(repo), "pkg", "golden.json").read_text() == text, "the hand block moved"


def probe_ownership_needs_the_marker_line(module, fixtures: dict) -> None:
    """A hook carrying only a comment that opens with the marker text is somebody else's: both verbs refuse it and
    leave it untouched, where the marker's *substring* made it the installer's and put a block in it."""
    repo = hook_repo(fixtures["root"])
    path = module.hook_path(str(repo))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n" + HAND)
    _refused(module, lambda: module.install(str(repo), "pkg", "golden.json"), "not written by this installer")
    _refused(module, lambda: module.uninstall(str(repo)), "not written by this installer")
    assert path.read_text() == "#!/bin/sh\n" + HAND, "the file was rewritten, and it was not the installer's"


def probe_an_unreadable_hook_refuses(module, fixtures: dict) -> None:
    """A hook the installer cannot read is refused with the path in the message, not raised out of it. The hook path
    is a directory, so the failure needs no permission bits and holds for any user."""
    repo = hook_repo(fixtures["root"])
    path = module.hook_path(str(repo))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.mkdir()
    _refused(module, lambda: module.install(str(repo), "pkg", "golden.json"), "cannot be read")
    _refused(module, lambda: module.uninstall(str(repo)), "cannot be read")
    assert path.is_dir(), "the installer wrote over a path it could not read"


def probe_crlf_bytes_survive(module, fixtures: dict) -> None:
    """The bytes the installer did not write come back unchanged, CRLF and all: the file is read and written without
    newline translation, so a re-install is not a re-encoding."""
    repo = hook_repo(fixtures["root"])
    path = module.install(str(repo), "pkg", "golden.json")
    crlf = HAND.replace("\n", "\r\n")
    path.write_bytes(b"#!/bin/sh\r\n" + crlf.encode() + path.read_bytes()[len("#!/bin/sh\n"):])
    module.install(str(repo), "pkg", "golden.json")
    text = path.read_bytes()
    assert crlf.encode() in text, "the CRLF bytes the installer did not write were translated away"
    assert b"echo reminder-a\r\n" in text and b"echo reminder-b\r\n" in text, "a hand line lost its ending"


def probe_the_block_is_added_lf(module, fixtures: dict) -> None:
    """The other half of the same promise, and the half nothing could see: in a hook whose own lines end CRLF the block
    goes in with LF endings, so a wholly-CRLF hook comes out mixed. It is measured on the bytes the file holds, from
    the block's own marker line to the end, and never against ``guard_block``: a writer that emitted CRLF would be
    compared with itself and the row would pass, which is the shape of a gate that cannot fail."""
    repo = hook_repo(fixtures["root"])
    path = module.install(str(repo), "pkg", "golden.json")
    crlf = HAND.replace("\n", "\r\n")
    path.write_bytes(b"#!/bin/sh\r\n" + crlf.encode() + path.read_bytes()[len("#!/bin/sh\n"):])
    module.install(str(repo), "pkg", "golden.json")
    installed = path.read_bytes()
    assert crlf.encode() in installed, "the hook's own lines are not CRLF, so there is no mixed file to measure"
    guard = installed[installed.rindex(module.MARKER.encode()):]     # the last marker line is the block's own
    assert b"\r\n" not in guard, ("the block was written in the hook's own ending, so the file is not mixed and the "
                                  "manual's 'its own block it writes with LF endings' is false")
    assert guard.endswith(b"exit 0\n"), "the block does not close on an LF line"


def probe_stranding_is_refused(module, fixtures: dict) -> None:
    """A hook whose own ``exit 0`` has commands under it leaves the block nowhere to run: the install refuses it and
    the file is left exactly as it was, rather than a guard reported installed and dead."""
    repo = hook_repo(fixtures["root"])
    path = module.install(str(repo), "pkg", "golden.json")
    before = past_an_exit(path, repo, module)
    _refused(module, lambda: module.install(str(repo), "pkg", "golden.json"), "ends the shell above where")
    assert path.read_text() == before, "the refused install wrote the file anyway"


INSTALL_OVERWRITES = "    _write_hook(path, above + block + below)\n"
SETTLE = '    above, below = _before_the_end(strip_guard(existing, str(path))) if existing is not None else (SHEBANG, "")\n'
STALE = "        i = end + 1\n"
IDENTITY = "        end = own_block_at(lines, i)              # the block this installer wrote, by its whole shape\n"
OWNERSHIP = "    return any(is_own_marker_line(line) for line in text.splitlines())\n"
READ_REFUSAL = ('    except OSError as e:\n'
                '        raise HookRefused(f"{path}: cannot be read ({type(e).__name__}: {e.strerror or e}); "\n'
                '                          f"leaving the file alone") from None\n')
READ_NEWLINE = '        with open(path, "r", encoding="utf-8", errors="replace", newline="") as f:\n'
STRANDING = ('    stranded = _stranded(above)\n'
             '    if stranded is not None:\n'
             '        raise HookRefused(f"{path}: {stranded!r} ends the shell above where the guard block goes, so the block would "\n'
             '                          f"be installed and never run; move that line, or merge the guard in by hand")\n')
UNINSTALL_TAIL = ('    if rest.strip() in ("", SHEBANG.strip()):\n'
                  "        path.unlink()                # nothing but the shebang: the file was this installer's to take\n"
                  "    else:\n"
                  "        _write_hook(path, rest)      # what the file carried besides the guard stays\n")
BLOCK_CLOSES = 'exit 0\n"""\n'                                  # the last line guard_block writes, and the f-string's end
BLOCK_CLOSES_CRLF = 'exit 0\n""".replace("\\n", "\\r\\n")\n'

MUTATIONS: list[Mutation] = [
    Mutation(
        name="install-rewrites-the-file",
        old=INSTALL_OVERWRITES,
        new="    _write_hook(path, SHEBANG + block)\n",
        test=PRESERVE_TEST,
        probe=probe_install_keeps_the_block,
        note="the defect itself: the file is written from the installer's own text, so everything else goes",
    ),
    Mutation(
        name="block-lands-under-an-exit",
        old=SETTLE,
        new='    above, below = ((SHEBANG if existing is None else strip_guard(existing, str(path))), "")\n',
        test=STRANDED_TEST,
        probe=probe_install_keeps_the_block,
        expect=("AssertionError", "OverBudget", "HookRefused"),
        note="the block is appended at the last byte of the file, so a hook whose own last command is `exit 0` "
             "carries a guard that never runs -- every byte preserved, and the guard dead. Since the stranding line "
             "is looked for, this mutant is refused instead: either way the promise fails loudly",
    ),
    Mutation(
        name="stale-block-left-behind",
        old=STALE,
        new="        i += 1\n",
        test=PRESERVE_TEST,
        probe=probe_install_keeps_the_block,
        note="only the marker line is taken out, so the hook carries two guard blocks, at two budgets",
    ),
    Mutation(
        name="uninstall-deletes-the-file",
        old=UNINSTALL_TAIL,
        new="    path.unlink()\n",
        test=UNINSTALL_TEST,
        probe=probe_uninstall_keeps_the_block,
        note="the deletion install carried one function down: the guard goes and the file with it",
    ),
    Mutation(
        name="marker-text-is-the-identity",
        old=IDENTITY,
        new=("        end = next((n for n in range(i + 1, len(lines)) if lines[n].strip() == \"exit 0\"), None)\n"
             "        if end is None:\n"
             "            raise HookRefused(f\"{where}: the guard block's marker has no closing `exit 0` under it\")\n"),
        test=HAND_TEST,
        probe=probe_the_hand_comment_is_kept,
        note="the finding itself: any line that begins with the marker text starts the block, which runs to the next "
             "bare `exit 0` -- somebody else's block, cut to the exit this installer's block ends in",
    ),
    Mutation(
        name="ownership-by-marker-substring",
        old=OWNERSHIP,
        new="    return MARKER in text\n",
        test=OWNED_TEST,
        probe=probe_ownership_needs_the_marker_line,
        note="ownership is the marker's substring, so a file holding only a comment that opens with the marker text "
             "counts as the installer's and gets a guard block appended to somebody else's hook",
    ),
    Mutation(
        name="unreadable-hook-raises",
        old=READ_REFUSAL,
        new=READ_REFUSAL.replace("except OSError", "except ValueError"),
        test=UNREADABLE_TEST,
        probe=probe_an_unreadable_hook_refuses,
        note="the read's error is not turned into a refusal, so a raw PermissionError (or IsADirectoryError) leaves "
             "the installer instead of a message naming the file it left alone",
    ),
    Mutation(
        name="crlf-translated-away",
        old=READ_NEWLINE,
        new='        with open(path, "r", encoding="utf-8", errors="replace") as f:\n',
        test=CRLF_TEST,
        probe=probe_crlf_bytes_survive,
        note="the file is read with newline translation, so every CRLF it carries is rewritten as LF: the installer "
             "re-encodes bytes it did not write. (The write side's newline=\"\" is not separable from this on a "
             "POSIX host, where os.linesep is \"\\n\"; it is here for the same reason, and this row measures the read)",
    ),
    Mutation(
        name="stranding-not-refused",
        old=STRANDING,
        new="    stranded = None\n",
        test=REFUSE_STRANDED_TEST,
        probe=probe_stranding_is_refused,
        note="an earlier `exit 0` above the block's place is not looked for, so a hook with commands under it gets a "
             "guard installed where it can never run",
    ),
    Mutation(
        name="block-written-in-the-hook-ending",
        old=BLOCK_CLOSES,
        new=BLOCK_CLOSES_CRLF,
        test=CRLF_TEST,
        probe=probe_the_block_is_added_lf,
        note="the block is written in whatever ending the hook uses, so a wholly-CRLF hook stays wholly CRLF: every "
             "byte kept, and the manual's 'its own block it writes with LF endings' false. No comparison against "
             "`guard_block` can show it -- that moves with the writer -- so the test and the probe read the installed "
             "file's bytes",
    ),
]
