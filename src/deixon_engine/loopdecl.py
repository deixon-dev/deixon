"""``\\* @loop <name>: <threads>`` declarations: which modelled threads are tasks of ONE asyncio event loop.

The tag's grammar is ``confirm``'s: the ids may be literals (``1, 2``, ``"a"``), ``m..n``, a set
``{...}``, or the name of a definition or cfg constant that holds one. This module is the replay's reader of it
(``repro.reproduce``). It delegates to ``confirm``'s evaluator (``_set_value`` with the cfg's
constants, and the TLC fallback ``_tlc_loop_ids``), so the replay and the static confirmation read one
grammar. A reader here never raises: an unreadable tag is a problem in the result.
"""

from pathlib import Path


class _Every:
    """A thread set that contains every id (no counterexample to check the tag against)."""
    def __contains__(self, _):
        return True


def loop_ids(text: str, mod, conf) -> list[str] | None:
    """The thread ids an @loop tag lists (``confirm._loop_ids``); None when unreadable."""
    from .confirm import _loop_ids
    return _loop_ids(text, mod, conf)


def loop_declarations(spec: str | Path | None, cfg: str | Path | None = None,
                      threads: set[str] | None = None) -> tuple[dict[str, str], list[str]]:
    """(thread -> loop name, problems) from the ``@loop`` tags of the spec at ``spec``, read exactly as
    ``confirm._loop_decls`` reads them (its cfg's constants resolve a name; TLC is asked when they cannot). With
    ``threads``, a tag naming a thread outside it is a problem. No spec, or one that cannot be read, declares
    nothing."""
    if spec is None:
        return {}, []
    from .confirm import _loop_decls, _tlc_loop_ids
    from .tla.cfg import load_cfg
    from .tla.text import load_module
    try:
        mod = load_module(spec)
    except (OSError, ValueError) as exc:
        return {}, [f"the spec {spec} could not be read for @loop tags: {exc}"]
    conf = None
    if cfg is not None:
        try:
            conf = load_cfg(cfg)
        except (OSError, ValueError):
            conf = None
    if conf is None:
        from types import SimpleNamespace
        conf = SimpleNamespace(constants={})
    tlc = (lambda what: _tlc_loop_ids(Path(spec), Path(cfg), what)) if cfg is not None else None
    return _loop_decls(mod, conf, threads if threads is not None else _Every(), tlc=tlc)
