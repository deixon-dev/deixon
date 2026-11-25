// Alloy specification: Bitmap-Allocation List Consistency
// Domain: 21-Structural-Consistency-Coherence
// Name: partition-integrity-002

module Spec

sig AllocationState {
  bitmap: set Int,  // set of allocated blocks
  allocList: set Int  // allocation list
}

fact consistency {
  // Bitmap and allocation list must agree
  all a: AllocationState |
    a.bitmap = a.allocList
}

pred correctState {
  // Bitmap and list agree
  some a: AllocationState |
    a.bitmap = a.allocList && some a.bitmap
}

pred inconsistentState {
  // Bitmap and list disagree
  some a: AllocationState |
    a.bitmap != a.allocList
}

assert bitmapConsistency {
  correctState => (all a: AllocationState | a.bitmap = a.allocList)
}

check bitmapConsistency for 10
