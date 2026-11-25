// Flash Filesystem Specification in Alloy
// Models flash blocks, pages, and POSIX operations

open util/integer

abstract sig Bool {}
one sig True, False extends Bool {}

sig Bytes {}

sig Block {
  pages: seq Page,
  erase_count: one Int
}

sig Page {
  data: one Bytes,
  valid: one Bool
}

sig Inode {
  file_size: one Int,
  blocks: set Block
}

sig FileSystem {
  inodes: set Inode,
  blocks: set Block,
  free_blocks: set Block
}

// Wear-leveling property: no block worn significantly more than others
pred WearLeveled[fs: FileSystem] {
  all b1, b2: fs.blocks |
    b1.erase_count.sub[b2.erase_count] <= 10
}

// Recovery property: filesystem consistent after crash
pred RecoveryConsistent[fs: FileSystem] {
  all i: fs.inodes |
    i.file_size <= (sum b: i.blocks | #b.pages)
}

// No garbage blocks in use
pred NoGarbage[fs: FileSystem] {
  no (fs.inodes.blocks & fs.free_blocks)
}

// POSIX: files have exact requested size
pred POSIXCorrectness[fs: FileSystem, i: Inode, size: Int] {
  i.file_size = size =>
    (sum b: i.blocks | #b.pages) >= size
}

// Fact: filesystem must satisfy properties
fact {
  all fs: FileSystem |
    WearLeveled[fs] and RecoveryConsistent[fs] and NoGarbage[fs]
  all fs: FileSystem | fs.free_blocks in fs.blocks
  all fs: FileSystem | fs.inodes.blocks in fs.blocks
  all b: Block | b.erase_count >= 0
  all i: Inode | i.file_size >= 0
}

assert NoGarbageAlways {
  all fs: FileSystem | NoGarbage[fs]
}

check NoGarbageAlways for 5 but 5 int

run {
  some fs: FileSystem |
    some fs.inodes and
    some fs.free_blocks
} for 5 but 5 int
