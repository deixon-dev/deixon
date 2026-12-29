# `dx-java-extract.jar` (`src/deixon_engine/tools/`)

The Java extractor for deixon, built from this repository's
`extractors/java/` and kept in the package, beside the checkers' jars, so that a session, or an installed engine,
needs no Maven to analyse Java code (since 2026-10-30; before it, the jar was this directory's).

| | |
|---|---|
| sha256 | `1aeb9ac9348689e429833ce168a717ead45f58bd751b32bab7c5db302b47064d` (2026-12-29: `typed_args` rows gain `index`, the parameter position the argument binds (tails B1; varargs tail binds n-1); no other output changes; before it, `65653174…`, 2026-12-29: per-overload rows in `overload_rows` plus `qtarget` binds (S0-d); merged rows unchanged apart from the new key; before it, `e2871301…`, 2026-12-29: `tries` handlers gain caught types and `throw_lines` gain kinds (S0-b reshape); no other output changes; before it, `8228bb18…`, 2026-12-29: function rows gain `blocking` (S0-a waits: the JDK op table, the name-verb fallback, the lock path); no other output changes; before it, `9c8bae1a…`, 2026-12-24: source roots derived from package and path together; `source_roots` key; resolution moves where the solver now finds project types; before it, `77bfcc7a…`, 2026-12-23: the solver-failure fallback emits a `typed_args` row only for a provable binding (0.8.0 handed-body facts); `typed_args` rows otherwise omitted or retyped, no other output changes; before it, `e38f9c4d…`, 2026-11-24: the Java package renamed to `dev.deixon`, artifact `dx-java-extract.jar`; no output changes; before it, `6d9725e9…`, 2026-11-16: the Java package renamed; no output changes; before it, `792d73b1…`, 2026-11-01: a call's receiver is typed once, so a chain the solver cannot type costs linear time, not 2^n; no output changes; before it, `7cf2f37a…`, 2026-11-01: `synchronized` acquisitions gain `on` and `type`; a `lock()` on a lock field reached through a local gains `on`, `type` and `local`, and is paired with its `unlock()` per receiver; before it, `9655a9d2…`, 2026-11-01: function rows gain `throws`, `throw_lines` and `tries`; before it, `8ceca433…`, 2026-11-01: a field accessed through an effectively final local or a final field, while that receiver's own monitor is held, also holds the monitor its class gives itself; before it, `7a947493…`, 2026-10-31: a write through an element a container field hands back, such as `m.get(k).add(v)`, is a write of the field; before it, `d2d950e3…`, 2026-10-31: a call on a project method's result is typed by the method's declared return type, when its overloads agree; before it, `ff2711fe…`: a task held in a local is a start's target; an unresolved project `Thread` subclass is qualified, and its constructor's arguments are not tasks; before it, `6876e1aa…`, field rows gain `type_args`; before that, `6b5986f6…`, anonymous classes named by position; before that, `71373ddd…`, the `executor` key; before that, `74255ca6…`, `returns` rows; before that, `f1aeccb2…`, `params` and `args`; before that, `4e606af9…`, `guards` and `defs`, and before that `06d12f80…`, the first extractor) |
| built from | `extractors/java/` in the commit that adds or last changes this file |
| build | `mvn -q -f extractors/java/pom.xml clean package && cp extractors/java/target/dx-java-extract.jar src/deixon_engine/tools/` (reproducible: `project.build.outputTimestamp` is pinned, so the same sources give the same bytes) |
| JDK | Homebrew OpenJDK 26.0.1 compiling with `--release 17`; runs on Java 17+ |
| Maven | 3.9.16; plugins `maven-compiler-plugin` 3.13.0, `maven-shade-plugin` 3.6.0 |

## Bundled dependencies (shaded into the jar)

| artifact | version | license | admitted under |
|---|---|---|---|
| `com.github.javaparser:javaparser-symbol-solver-core` and `javaparser-core` | 3.28.2 | dual LGPL-3.0 / Apache-2.0 | Apache-2.0 |
| `org.javassist:javassist` | 3.31.0-GA | tri MPL-1.1 / LGPL-2.1 / Apache-2.0 | Apache-2.0 |
| `com.google.guava:guava` | 33.6.0-jre | Apache-2.0 | Apache-2.0 |
| `com.google.guava:failureaccess` | 1.0.3 | Apache-2.0 | Apache-2.0 |
| `com.google.guava:listenablefuture` | 9999.0-empty-to-avoid-conflict-with-guava (an empty stub) | Apache-2.0 | Apache-2.0 |
| `org.jspecify:jspecify` | 1.0.0 | Apache-2.0 | Apache-2.0 |
| `com.google.errorprone:error_prone_annotations` | 2.47.0 | Apache-2.0 | Apache-2.0 |
| `com.google.j2objc:j2objc-annotations` | 3.1 | Apache-2.0 | Apache-2.0 |
| `org.checkerframework:checker-qual` | 3.55.1 | MIT | MIT |

All were fetched from Maven Central on 2026-10-28.

## Rebuilding

After any change under `extractors/java/`, rebuild, copy the jar to `src/deixon_engine/tools/` and update the hash above in the same commit.
`tests/test_java_extractor.py` and `tests/test_java_slices.py` run against this jar.
