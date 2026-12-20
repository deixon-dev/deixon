module c11

sig Manifest {}

-- @req R1
sig DataFile {
  declaredIn: one Manifest
}

-- @req R2
sig Wheel {
  manifest: one Manifest,
  bundles: set DataFile
}

-- @req R3
fact WheelBundlesExactlyDeclared {
  all w: Wheel | w.bundles = { d: DataFile | d.declaredIn = w.manifest }
}

-- @req R3
assert BundledFilesMatchManifest {
  all w: Wheel | w.bundles = w.manifest.~declaredIn
}

run Witness { some w: Wheel | some w.bundles } for 4
check BundledFilesMatchManifest for 4
