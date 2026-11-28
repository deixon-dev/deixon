"""Why Node trees got almost no slice proposals, fixed.

- Cause 2: a UMD module (exports assigned inside an immediately invoked function) exported nothing, so none of its
  functions was public and the caller context had no entry. ``_File.iife_exports`` reads those exports.
- Cause 1: callback and emitter code interleaves at event handlers and I/O completions, not across ``await``.
  Handlers registered with ``.on``/``.once``/``addListener`` (``event``) and error-first callbacks passed last
  (``callback``) are now deferral edges, paired under the deferral rule like timers.
- Cause 3 (classification) is in ``tests/test_node_contract.py``'s matrix.
"""

import json
from pathlib import Path

import pytest

from deixon_engine.index.node import extract
from deixon_engine.mcp.server import build_server


def _tree(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return root


@pytest.fixture(autouse=True)
def _no_cache(monkeypatch):
    monkeypatch.setenv("DX_NODE_CACHE", "0")


def _candidates(root: Path) -> list[str]:
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(root), "handler tests run outside a run")
    facts = build_server(prerequisite_problems=[])._tool_manager._tools["concurrency_facts"].fn
    out = facts(root=str(root))
    out = json.loads(out) if isinstance(out, str) else out
    return sorted(c["state"] for c in out["candidates"])


UMD = """(function () {
  var lib = {};
  var count = 0;
  lib.add = function () { count = count + 1; };
  lib.reset = function () { count = 0; };
  if (typeof module !== 'undefined' && module.exports) { module.exports = lib; } else { this.lib = lib; }
}());
"""

HANDLERS = """'use strict';
const fs = require('fs');
class Stream {
  constructor(sock) { this.sock = sock; this.ended = false; this.trailers = null; this.cache = null; this.total = 0; }
  start() {
    this.sock.on('end', () => { this.ended = true; });
    this.sock.on('trailers', (t) => { if (!this.ended) { this.trailers = t; } });
  }
  load(path) { fs.readFile(path, (err, data) => { if (this.cache === null) { this.cache = data; } }); }
  reset() { this.cache = null; }
  sum(xs) { xs.forEach((e) => { this.total = this.total + e; }); }
  clear() { this.total = 0; }
}
module.exports = Stream;
"""


def test_a_umd_modules_members_are_public(tmp_path):
    root = _tree(tmp_path, {"package.json": '{"name": "u"}\n', "lib/u.js": UMD})
    public = {f["q"].rsplit(".", 1)[-1]: f["public"] for f in extract(root)["functions"]}
    assert public["add"] and public["reset"]


def test_control_a_function_exported_by_no_module_scope_assignment_stays_private(tmp_path):
    # module.exports assigned inside an ordinary function (called later, not at load) exports nothing at load
    src = UMD.replace("(function () {", "function install() {").replace("}());", "}\n")
    root = _tree(tmp_path, {"package.json": '{"name": "u"}\n', "lib/u.js": src})
    public = {f["q"].rsplit(".", 1)[-1]: f["public"] for f in extract(root)["functions"]}
    assert not public.get("add") and not public.get("reset")


def test_handlers_and_error_first_callbacks_are_deferral_edges(tmp_path):
    root = _tree(tmp_path, {"package.json": '{"name": "s"}\n', "lib/s.js": HANDLERS})
    kinds = sorted((e["kind"], e["method"]) for e in extract(root)["deferred"])
    assert kinds == [("callback", "readFile"), ("event", "on"), ("event", "on")]   # forEach's callback: none


def test_an_event_race_and_an_io_callback_race_become_candidates_and_a_sync_callback_does_not(tmp_path):
    root = _tree(tmp_path, {"package.json": '{"name": "s"}\n', "lib/s.js": HANDLERS})
    assert _candidates(root) == ["lib.s.Stream.cache", "lib.s.Stream.ended"]


NAMED = """'use strict';
function start (stream) {
  stream.once('end', onEnd);
  stream.once('trailers', onTrailers);
}
function onEnd () { this.ended = true; }
function onTrailers () { if (!this.ended) { this.trailers = 1; } }
module.exports = { start };
"""


def test_a_module_function_passed_by_name_is_a_handler_edge(tmp_path):
    # a common style: stream.once('end', onEnd) with a hoisted module-level onEnd (the name is in no call scope)
    root = _tree(tmp_path, {"package.json": '{"name": "n"}\n', "lib/n.js": NAMED})
    edges = sorted((e["kind"], e["callback"]) for e in extract(root)["deferred"])
    assert edges == [("event", "lib.n.onEnd"), ("event", "lib.n.onTrailers")]
