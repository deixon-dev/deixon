module c5

sig Commit {}
sig Toolchain {}
sig Hash {}

-- @req R1
sig Build {
  commit: one Commit,
  toolchain: one Toolchain,
  hash: one Hash
}

-- @req R2
sig Artifact {
  build: one Build
}

-- @req R3
fact OneBuildPerCommitAndToolchain {
  all c: Commit, t: Toolchain | lone { b: Build | b.commit = c and b.toolchain = t }
}

-- @req R3
assert CommitAndToolchainDetermineAtMostOneBuild {
  no disj b1, b2: Build | b1.commit = b2.commit and b1.toolchain = b2.toolchain
}

run Witness { some Artifact } for 4
check CommitAndToolchainDetermineAtMostOneBuild for 4
