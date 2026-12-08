# Security policy

deixon is maintained by one person. This policy says what you can expect, honestly.

## Supported versions

Only the **latest release** gets security fixes. Older releases are not patched; upgrade to the latest.

## Reporting a vulnerability

Please **don't open a public issue** for a security problem. Use GitHub's private vulnerability reporting: on this
repository's **Security** tab, choose **Report a vulnerability**. Only the maintainer sees the report.

Include what you found, how to reproduce it, and the version (`python3 -c "import deixon_engine;
print(deixon_engine.__version__)"`) or commit.

## What to expect

- **Acknowledgement:** I aim to reply within 7 days. This is a one-person project, so it can take longer; if you
  hear nothing in 14 days, a polite nudge on the same report is welcome.
- **Fixes:** best effort, in a new release, credited to you unless you prefer otherwise. There is no guaranteed
  fix time.
- **Disclosure:** coordinated. Please allow up to 90 days from your report before publishing details, or less if
  a fix ships sooner. If a vulnerability is being actively exploited, say so and I will prioritise it.

## Scope

deixon reads code trees you point it at and runs model checkers over models of them. It never runs code from those
trees to reach a verdict: confirmation is static. The one fresh-run exception is `model_derived_tests`, which runs code
through an agent-written adapter, as guidance, not as a verdict. One legacy path still runs code from your tree: the
**recorded-call replay**, which with `DEIXON_REPLAY` set re-executes a `reproduce_*` call recorded before deixon went
static-only, when the tree's own recorded evidence choice allows that mode. No fresh call reaches it, and it reaches no
verdict. Reading a Lean project starts no `lean`, `lake` or `elan`: the build helper a Lake-based reader once used
(`index/lean.py::_ensure_build`) is still shipped, but no product code calls it, and a test keeps it that way
(`tests/test_lean_nospawn.py`). Of special interest:

- anything that lets a scanned tree run code or write outside its own temporary or `.deixon/` folders without
  being asked;
- forging or bypassing the signed driver envelope (bot teams);
- downloaded checker jars being used without their pinned hash.

Findings that deixon reports *about your code* are not vulnerabilities in deixon; report a wrong finding as a
normal issue.
