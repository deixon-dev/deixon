# `dx-java-replay.jar`

The Java replay shim: the breakpoint scheduler
(`dev.deixon.replay.Controller`), the replayed JVM's entry point (`Main`) and the harness interface (`Harness`).
Built from this repository's `shims/java/` and kept here so that a session needs no Maven to replay Java code.
`src/deixon_engine/repro_java.py` runs it (`DX_JAVA_REPLAY_JAR` overrides the path).

| | |
|---|---|
| sha256 | `49e7f8a1321bad0291c567c6af7b746201a5a11204e792a9718533a0804925e0` (2026-11-24: package `dev.deixon`, artifact `dx-java-replay.jar`; no output changes; before it, `9fa4fd99…`, 2026-11-24: `finish()` tolerates the target disconnecting first — JDK 17 races there; before it, `46746dec…`) |
| built from | `shims/java/` in the commit that adds or last changes this file |
| build | `mvn -q -f shims/java/pom.xml clean package && cp shims/java/target/dx-java-replay.jar tools/` (reproducible: `project.build.outputTimestamp` is pinned, so the same sources give the same bytes) |
| JDK | Homebrew OpenJDK 26.0.1 compiling with `--release 17`; the controller needs a JDK with `jdk.jdi` (a JRE has none) |
| Maven | 3.9.16; plugin `maven-compiler-plugin` 3.13.0 |

## Dependencies

None. The controller uses the JDK's own Java Debug Interface (`jdk.jdi`), so nothing third-party is bundled.
