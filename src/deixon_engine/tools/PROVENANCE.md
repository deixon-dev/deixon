# Solver JARs: fetched verified, never bundled

The solvers are never bundled. `tla2tools.jar` and `alloy.jar` are fetched on first use from the pinned
upstream release assets in `jars.yaml`, verified against their sha256
hashes, and cached in `~/.cache/deixon/tools` (override with
`DX_TOOLS_DIR`). An entry with a `mirror` is fetched from it first: the
same bytes, unmodified, as an asset of this project's `solvers-vN`
release, with upstream as the fallback; either source must match the
hash. A hash mismatch re-downloads once, then refuses: a
corrupt solver must never silently judge.

The Alloy pin is upstream v6.2.0's `org.alloytools.alloy.dist.jar`.
TLC is upstream v1.8.0, a pre-release that upstream rebuilds under the
same tag: the 2026-11-19 rebuild (`fdffef24…`, TLC 2026.11.19.180144)
is the pinned one, mirrored unmodified as `solvers-v1/tla2tools.jar`
(licence files are inside the jar).

`dx-java-extract.jar` is different: it ships in the package. Its own
code is built from `extractors/java/`, and it bundles (shades) these
third-party libraries, each under a permissive licence; where a library
offers a choice, it is used under the Apache License 2.0:

| library | version | licence | used under |
|---|---|---|---|
| JavaParser (`javaparser-core`, `javaparser-symbol-solver-core`) | 3.28.2 | LGPL-3.0 or Apache-2.0 | Apache-2.0 |
| Javassist | 3.31.0-GA | MPL-1.1, LGPL-2.1 or Apache-2.0 | Apache-2.0 |
| Guava (with `failureaccess`, `listenablefuture`) | 33.6.0-jre | Apache-2.0 | Apache-2.0 |
| JSpecify | 1.0.0 | Apache-2.0 | Apache-2.0 |
| Error Prone annotations | 2.47.0 | Apache-2.0 | Apache-2.0 |
| J2ObjC annotations | 3.1 | Apache-2.0 | Apache-2.0 |
| Checker Framework qualifiers (`checker-qual`) | 3.55.1 | MIT | MIT |

`tools/PROVENANCE-dx-java-extract.md` in the repository records the
build.

`apalache.tgz` is the Apalache symbolic model checker (Apache-2.0),
pinned in `jars.yaml` like the jars and extracted under the cache by
`fetch.resolve_apalache`. Apalache needs an SMT solver at run time: `z3`
on `PATH` (or `DEIXON_Z3`), checked when Apalache runs, never at
install — a backend used by one path must not gate the rest.

`dx-go-extract` is our own code too, but it is never shipped as a
binary: its Go source lives in `tools/go-extract/` (module `dx-go-extract`,
dependency `golang.org/x/tools` pinned by `go.sum`), shipped in the wheel,
and the engine builds it with the local Go toolchain on
first use into the user tool cache, named by the sources' hash. A Go binary
is per-platform, so vendoring binaries would replay per-OS wheel matrices;
the toolchain build is one path. `DX_GO_EXTRACT` overrides the binary.
