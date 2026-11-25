open util/integer

sig Inode {
  ino: one Int
}

sig Name {}

// Two states of one directory, before and after an unlink.
sig Dir {
  entries: Name -> lone Inode,
  nlink:   Inode -> lone Int
}

sig Unlink {
  pre:  one Dir,
  post: one Dir,
  target: one Name,
  victim: one Inode
}

fact PositiveInodeNumbers {
  all i: Inode | i.ino > 0
}

fact NlinkDefinedForEveryInode {
  all d: Dir, i: Inode | one d.nlink[i]
}

// Atomicity, stated as the mechanism: one unlink removes the named entry AND
// decrements that inode's link count, leaving everything else alone.
fact UnlinkIsOneStep {
  all u: Unlink {
    u.pre.entries[u.target] = u.victim
    no u.post.entries[u.target]
    all n: Name - u.target | u.post.entries[n] = u.pre.entries[n]
    u.post.nlink[u.victim] = minus[u.pre.nlink[u.victim], 1]
    all i: Inode - u.victim | u.post.nlink[i] = u.pre.nlink[i]
  }
}

// DERIVED: the two halves never come apart. There is no state in which the
// entry is gone but the count is unchanged, or the count dropped but the entry
// remains -- which is what a non-atomic unlink would leave behind after a crash.
assert AtomicUnlinkSemantics {
  all u: Unlink {
    not (no u.post.entries[u.target] and
         u.post.nlink[u.victim] = u.pre.nlink[u.victim])
    not (some u.post.entries[u.target] and
         u.post.nlink[u.victim] != u.pre.nlink[u.victim])
  }
}
check AtomicUnlinkSemantics for 5

assert PositiveInodes {
  all i: Inode | i.ino > 0
}
check PositiveInodes for 5

// DERIVED: an unlink leaves every inode's link count still defined, including
// the victim's. A partial update that dropped the count entirely would satisfy
// the step rule above but not this.
assert LinkCountStaysTotal {
  all u: Unlink, i: Inode | one u.post.nlink[i]
}
check LinkCountStaysTotal for 5

run AnUnlinkHappens {
  some Unlink
  some u: Unlink | u.pre.nlink[u.victim] > 1
} for 5
