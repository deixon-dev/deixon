import Lake
open Lake DSL

package extract where
  version := v!"0.1.0"

@[default_target]
lean_exe extract where
  root := `Main
