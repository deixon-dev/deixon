"""Recorded raw documents per language: an oracle outside each extractor.

The extractor determinism tests compare an extractor against itself: two calls to the same
extractor agree even when the extractor is wrong. This module records a raw document for each
language the engine reads (Java, Go, Node, Lean text, Python) as a literal in this file, builds
a constructed fixture tree of its own for each language, runs the shipped extractor on that
tree, and asserts the canonical JSON bytes match the recorded document exactly.

Two oracles stand outside the extractor:

* the recorded raw document, recorded once and compared byte for byte; and
* the constructed fixture source, which anchors every recorded row (declaration line, access
  line, call line, start line, import line, variable line, class kind, lock line) so a patch
  that moves both the extractor and the recorded document together is still caught.

Rule 12 is the ``MUTATIONS`` table at the bottom: one row per raw row family (files, classes,
functions, calls, accesses, acquires, starts, imports, vars) plus the row
``extractor-and-recorded-raw-moved-together``. Every row's ``old`` text is asserted to match
the shipped source it patches exactly once; its probe passes on the healthy extractor first
and must then raise ``AssertionError`` on a patched copy of the module.
"""

from __future__ import annotations

import importlib
import importlib.util
import itertools
import json
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

# --------------------------------------------------------------------------- constructed fixtures

FIXTURES = {
    "java": {
        "src/quarry/Book.java": '''package quarry;

import java.util.List;

class Book {
    private final Object seal = new Object();
    private int tally;

    Book() {
        tally = 0;
    }

    void stow() {
        synchronized (seal) {
            tally = tally + 1;
        }
    }

    int peek() {
        synchronized (seal) {
            return tally;
        }
    }

    int viaList(List<Integer> xs) {
        stow();
        return xs.size();
    }
}
''',
    },
    "go": {
        "go.mod": "module example.com/quarry\n\ngo 1.22\n",
        "book.go": '''package quarry

import "sync"

var total int

type Book struct {
\tmu    sync.Mutex
\ttally int
}

func (b *Book) Stow() {
\tb.mu.Lock()
\tb.tally++
\tb.mu.Unlock()
}

func (b *Book) Peek() int {
\tb.mu.Lock()
\tdefer b.mu.Unlock()
\treturn b.tally
}

func StowBoth(b *Book) {
\tgo b.Stow()
\tb.Stow()
}
''',
    },
    "node": {
        "book.js": '''const fs = require("fs");
const { Worker } = require("worker_threads");

const shared = { tally: 0 };

function stow(n) {
  shared.tally += n;
}

function peek() {
  return shared.tally;
}

class Book {
  constructor() {
    this.count = 0;
  }
  mark() {
    this.count = 1;
  }
}

function start() {
  const w = new Worker("./worker.js");
  stow(1);
  return { w, hit: fs.existsSync("x") };
}

module.exports = { stow, peek, Book, start, shared };
''',
    },
    "lean": {
        "Book.lean": '''import Std.Data.HashMap

namespace Quarry

structure Book where
  tally : Nat

def bump (r : IO.Ref Nat) : IO Unit := do
  let v ← r.get
  r.set (v + 1)

def readBack (r : IO.Ref Nat) : IO Nat :=
  r.get

def startBoth (r : IO.Ref Nat) : IO Nat := do
  let t ← IO.asTask (bump r) 0
  let _ ← IO.ofExcept t.get
  readBack r

end Quarry
''',
    },
    "python": {
        "book.py": '''import threading


class Book:
    def __init__(self):
        self.tally = 0
        self.lock = threading.Lock()

    def stow(self):
        self.lock.acquire()
        try:
            self.tally += 1
        finally:
            self.lock.release()

    def peek(self):
        self.lock.acquire()
        try:
            return self.tally
        finally:
            self.lock.release()
''',
    },
}

SOURCE_SUFFIXES = {
    "java": (".java",),
    "go": (".go",),
    "node": (".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".jsx", ".tsx"),
    "lean": (".lean",),
    "python": (".py",),
}

RAW_VERSION = {"java": 2, "go": 2, "node": 2, "lean": 3, "python": 2}

CLASS_KIND = {"java": "class", "go": "struct", "node": "class", "lean": "struct"}
FUNCTION_KEYWORD = {"go": "func ", "lean": "def ", "python": "def "}
START_MARKER = {"go": "go ", "node": "new Worker", "lean": "IO.asTask"}
NONEMPTY_FAMILIES = {
    "java": ("files", "classes", "functions", "imports"),
    "go": ("files", "classes", "functions", "vars", "starts", "imports"),
    "node": ("files", "classes", "functions", "starts", "vars", "imports"),
    "lean": ("files", "classes", "functions", "starts", "imports"),
    "python": ("files", "classes", "functions"),
}

#: Hand-recorded canonical JSON documents, one per language.  ``@INTERP@`` marks the running
#: interpreter's identity in the Python document's ``env`` block; it is filled from ``sys`` (not
#: from the extractor), so every row of every document is still compared byte for byte.
RECORDED = {
    'java': r"""{
 "args": {
  "src/quarry/Book.java": [
   {
    "args": [],
    "line": 26,
    "method": "stow"
   },
   {
    "args": [],
    "line": 27,
    "method": "size"
   }
  ]
 },
 "calls": {
  "external": 1,
  "resolved": 1,
  "unresolved": 0
 },
 "classes": [
  {
   "abstract": false,
   "bases": [],
   "digest": "8c88262a1f156637",
   "end": 29,
   "fields": [
    {
     "assigned": [],
     "final": true,
     "init": "new Object()",
     "line": 6,
     "name": "seal",
     "static": false,
     "type": "java.lang.Object",
     "type_args": [],
     "volatile": false
    },
    {
     "assigned": [
      "0",
      "tally + 1"
     ],
     "final": false,
     "init": "",
     "line": 7,
     "name": "tally",
     "static": false,
     "type": "int",
     "type_args": [],
     "volatile": false
    }
   ],
   "file": "src/quarry/Book.java",
   "kind": "class",
   "lib_ancestors": [],
   "module": "quarry.Book",
   "name": "quarry.Book",
   "public": false,
   "start": 5
  }
 ],
 "contracts": [],
 "defs": {
  "src/quarry/Book.java": [
   {
    "calls": [],
    "line": 6,
    "names": [
     "seal"
    ],
    "reads": [],
    "straight": true
   },
   {
    "calls": [],
    "line": 10,
    "names": [
     "tally"
    ],
    "reads": [],
    "straight": true
   },
   {
    "calls": [],
    "line": 15,
    "names": [
     "tally"
    ],
    "reads": [
     "tally"
    ],
    "straight": true
   }
  ]
 },
 "dxfacts_raw": 2,
 "files": [
  {
   "error": null,
   "package": "quarry",
   "path": "src/quarry/Book.java"
  }
 ],
 "functions": [
  {
   "abstract": false,
   "accesses": [
    {
     "construction": true,
     "final": true,
     "held": [],
     "line": 6,
     "recv": "self",
     "rw": "write",
     "state": "quarry.Book.seal",
     "static": false,
     "sync": false,
     "value": "libnew:java.lang.Object",
     "via": "attribute",
     "volatile": false
    },
    {
     "construction": true,
     "final": false,
     "held": [],
     "line": 10,
     "recv": "self",
     "rw": "write",
     "state": "quarry.Book.tally",
     "static": false,
     "sync": false,
     "value": "null",
     "via": "attribute",
     "volatile": false
    }
   ],
   "acquires": [],
   "anon_type": null,
   "blocking": [],
   "calls": [],
   "class": "quarry.Book",
   "digest": "86c5a10a9f03b5f9",
   "end": 11,
   "file": "src/quarry/Book.java",
   "kind": "constructor",
   "module": "quarry.Book",
   "public": false,
   "publishes_self": false,
   "q": "quarry.Book.<init>",
   "returns_new": false,
   "returns_new_classes": [],
   "returns_self": false,
   "start": 6,
   "static": false,
   "synchronized": false,
   "throw_lines": [],
   "throws": false,
   "tries": []
  },
  {
   "abstract": false,
   "accesses": [
    {
     "construction": false,
     "final": true,
     "held": [],
     "line": 20,
     "recv": "self",
     "rw": "read",
     "state": "quarry.Book.seal",
     "static": false,
     "sync": false,
     "via": "attribute",
     "volatile": false
    },
    {
     "construction": false,
     "final": false,
     "held": [
      "quarry.Book.seal"
     ],
     "line": 21,
     "recv": "self",
     "rw": "read",
     "state": "quarry.Book.tally",
     "static": false,
     "sync": false,
     "via": "attribute",
     "volatile": false
    }
   ],
   "acquires": [
    {
     "end": 22,
     "line": 20,
     "lock": "quarry.Book.seal",
     "on": "seal",
     "type": "java.lang.Object"
    }
   ],
   "anon_type": null,
   "blocking": [],
   "calls": [],
   "class": "quarry.Book",
   "digest": "7ac353324b94c038",
   "end": 23,
   "file": "src/quarry/Book.java",
   "kind": "method",
   "module": "quarry.Book",
   "public": false,
   "publishes_self": false,
   "q": "quarry.Book.peek",
   "returns_new": false,
   "returns_new_classes": [],
   "returns_self": false,
   "start": 19,
   "static": false,
   "synchronized": false,
   "throw_lines": [],
   "throws": false,
   "tries": []
  },
  {
   "abstract": false,
   "accesses": [
    {
     "construction": false,
     "final": true,
     "held": [],
     "line": 14,
     "recv": "self",
     "rw": "read",
     "state": "quarry.Book.seal",
     "static": false,
     "sync": false,
     "via": "attribute",
     "volatile": false
    },
    {
     "construction": false,
     "final": false,
     "held": [
      "quarry.Book.seal"
     ],
     "line": 15,
     "recv": "self",
     "rw": "read",
     "state": "quarry.Book.tally",
     "static": false,
     "sync": false,
     "via": "attribute",
     "volatile": false
    },
    {
     "construction": false,
     "final": false,
     "held": [
      "quarry.Book.seal"
     ],
     "line": 15,
     "recv": "self",
     "rw": "write",
     "state": "quarry.Book.tally",
     "static": false,
     "sync": false,
     "value": "?",
     "via": "attribute",
     "volatile": false
    }
   ],
   "acquires": [
    {
     "end": 16,
     "line": 14,
     "lock": "quarry.Book.seal",
     "on": "seal",
     "type": "java.lang.Object"
    }
   ],
   "anon_type": null,
   "blocking": [],
   "calls": [],
   "class": "quarry.Book",
   "digest": "66f5000e3eb573e2",
   "end": 17,
   "file": "src/quarry/Book.java",
   "kind": "method",
   "module": "quarry.Book",
   "public": false,
   "publishes_self": false,
   "q": "quarry.Book.stow",
   "returns_new": false,
   "returns_new_classes": [],
   "returns_self": false,
   "start": 13,
   "static": false,
   "synchronized": false,
   "throw_lines": [],
   "throws": false,
   "tries": []
  },
  {
   "abstract": false,
   "accesses": [],
   "acquires": [],
   "anon_type": null,
   "blocking": [],
   "calls": [
    {
     "arg": false,
     "args": [],
     "at": "26:9",
     "held": [],
     "line": 26,
     "method": "stow",
     "qtarget": "quarry.Book.stow/0:",
     "recv": "self",
     "rtype": null,
     "status": "proj",
     "targets": [
      "quarry.Book.stow"
     ],
     "text": "stow()"
    },
    {
     "arg": false,
     "at": "27:19",
     "held": [],
     "line": 27,
     "method": "size",
     "qtarget": null,
     "recv": {
      "escapes": false,
      "local": "quarry.Book.viaList#xs",
      "values": [
       "param:quarry.Book.viaList#0"
      ]
     },
     "rtype": "java.util.List",
     "status": "ext",
     "targets": [],
     "text": "xs.size()"
    }
   ],
   "class": "quarry.Book",
   "digest": "1d8d67879334d814",
   "end": 28,
   "file": "src/quarry/Book.java",
   "kind": "method",
   "module": "quarry.Book",
   "public": false,
   "publishes_self": false,
   "q": "quarry.Book.viaList",
   "returns_new": false,
   "returns_new_classes": [],
   "returns_self": false,
   "start": 25,
   "static": false,
   "synchronized": false,
   "throw_lines": [],
   "throws": false,
   "tries": []
  }
 ],
 "guards": {
  "src/quarry/Book.java": []
 },
 "imports": {
  "src/quarry/Book.java": [
   "java.util.List"
  ]
 },
 "language": "java",
 "overload_rows": [
  {
   "accesses": [
    {
     "construction": true,
     "final": false,
     "held": [],
     "line": 10,
     "recv": "self",
     "rw": "write",
     "state": "quarry.Book.tally",
     "static": false,
     "sync": false,
     "value": "null",
     "via": "attribute",
     "volatile": false
    }
   ],
   "calls": [],
   "class": "quarry.Book",
   "end": 11,
   "file": "src/quarry/Book.java",
   "kind": "constructor",
   "module": "quarry.Book",
   "q": "quarry.Book.<init>/0:",
   "start": 9,
   "typed_args": []
  },
  {
   "accesses": [
    {
     "construction": false,
     "final": true,
     "held": [],
     "line": 20,
     "recv": "self",
     "rw": "read",
     "state": "quarry.Book.seal",
     "static": false,
     "sync": false,
     "via": "attribute",
     "volatile": false
    },
    {
     "construction": false,
     "final": false,
     "held": [
      "quarry.Book.seal"
     ],
     "line": 21,
     "recv": "self",
     "rw": "read",
     "state": "quarry.Book.tally",
     "static": false,
     "sync": false,
     "via": "attribute",
     "volatile": false
    }
   ],
   "calls": [],
   "class": "quarry.Book",
   "end": 23,
   "file": "src/quarry/Book.java",
   "kind": "method",
   "module": "quarry.Book",
   "q": "quarry.Book.peek/0:",
   "start": 19,
   "typed_args": []
  },
  {
   "accesses": [
    {
     "construction": false,
     "final": true,
     "held": [],
     "line": 14,
     "recv": "self",
     "rw": "read",
     "state": "quarry.Book.seal",
     "static": false,
     "sync": false,
     "via": "attribute",
     "volatile": false
    },
    {
     "construction": false,
     "final": false,
     "held": [
      "quarry.Book.seal"
     ],
     "line": 15,
     "recv": "self",
     "rw": "read",
     "state": "quarry.Book.tally",
     "static": false,
     "sync": false,
     "via": "attribute",
     "volatile": false
    },
    {
     "construction": false,
     "final": false,
     "held": [
      "quarry.Book.seal"
     ],
     "line": 15,
     "recv": "self",
     "rw": "write",
     "state": "quarry.Book.tally",
     "static": false,
     "sync": false,
     "value": "?",
     "via": "attribute",
     "volatile": false
    }
   ],
   "calls": [],
   "class": "quarry.Book",
   "end": 17,
   "file": "src/quarry/Book.java",
   "kind": "method",
   "module": "quarry.Book",
   "q": "quarry.Book.stow/0:",
   "start": 13,
   "typed_args": []
  },
  {
   "accesses": [],
   "calls": [
    {
     "arg": false,
     "args": [],
     "at": "26:9",
     "held": [],
     "line": 26,
     "method": "stow",
     "qtarget": "quarry.Book.stow/0:",
     "recv": "self",
     "rtype": null,
     "status": "proj",
     "targets": [
      "quarry.Book.stow"
     ],
     "text": "stow()"
    },
    {
     "arg": false,
     "at": "27:19",
     "held": [],
     "line": 27,
     "method": "size",
     "qtarget": null,
     "recv": {
      "escapes": false,
      "local": "quarry.Book.viaList#xs",
      "values": [
       "param:quarry.Book.viaList#0"
      ]
     },
     "rtype": "java.util.List",
     "status": "ext",
     "targets": [],
     "text": "xs.size()"
    }
   ],
   "class": "quarry.Book",
   "end": 28,
   "file": "src/quarry/Book.java",
   "kind": "method",
   "module": "quarry.Book",
   "q": "quarry.Book.viaList/1:java.util.List",
   "start": 25,
   "typed_args": []
  }
 ],
 "params": {
  "src/quarry/Book.java": [
   {
    "end": 11,
    "line": 9,
    "names": []
   },
   {
    "end": 17,
    "line": 13,
    "names": []
   },
   {
    "end": 23,
    "line": 19,
    "names": []
   },
   {
    "end": 28,
    "line": 25,
    "names": [
     "xs"
    ]
   }
  ]
 },
 "returns": {
  "src/quarry/Book.java": [
   {
    "calls": [],
    "line": 21,
    "reads": [
     "tally"
    ]
   },
   {
    "calls": [
     "xs.size"
    ],
    "line": 27,
    "reads": [
     "xs"
    ]
   }
  ]
 },
 "source_roots": {
  "roots": [
   "src"
  ],
  "unplaced": []
 },
 "starts": [],
 "typed_args": []
}""",
    'go': r"""{
 "args": {},
 "calls": {
  "external": 4,
  "resolved": 2,
  "unresolved": 0
 },
 "channels": {
  "allocs": [],
  "ops": []
 },
 "classes": [
  {
   "abstract": false,
   "bases": [],
   "digest": "9af57bf6bbc36411",
   "end": 10,
   "fields": [
    {
     "assigned": false,
     "final": false,
     "init": "",
     "line": 8,
     "name": "mu",
     "static": false,
     "type": "sync.Mutex",
     "type_args": [],
     "volatile": false
    },
    {
     "assigned": false,
     "final": false,
     "init": "",
     "line": 9,
     "name": "tally",
     "static": false,
     "type": "int",
     "type_args": [],
     "volatile": false
    }
   ],
   "file": "book.go",
   "kind": "struct",
   "lib_ancestors": [],
   "module": "",
   "name": "Book",
   "public": true,
   "start": 7
  }
 ],
 "contracts": [],
 "defs": {},
 "dxfacts_raw": 2,
 "files": [
  {
   "error": null,
   "package": "",
   "path": "book.go"
  }
 ],
 "functions": [
  {
   "abstract": false,
   "accesses": [
    {
     "construction": false,
     "final": false,
     "held": [
      "mutex:Book.mu"
     ],
     "line": 19,
     "recv": "?",
     "rw": "read",
     "state": "Book.mu",
     "static": false,
     "sync": false,
     "value": "?",
     "via": "attribute",
     "volatile": false
    },
    {
     "construction": false,
     "final": false,
     "held": [
      "mutex:Book.mu"
     ],
     "line": 20,
     "recv": "?",
     "rw": "read",
     "state": "Book.mu",
     "static": false,
     "sync": false,
     "value": "?",
     "via": "attribute",
     "volatile": false
    },
    {
     "construction": false,
     "final": false,
     "held": [
      "mutex:Book.mu"
     ],
     "line": 21,
     "recv": "?",
     "rw": "read",
     "state": "Book.tally",
     "static": false,
     "sync": false,
     "value": "?",
     "via": "attribute",
     "volatile": false
    }
   ],
   "acquires": [
    {
     "end": 22,
     "line": 19,
     "lock": "mutex:Book.mu",
     "on": "mutex",
     "type": "mutex"
    }
   ],
   "anon_type": "",
   "calls": [
    {
     "args": [],
     "argtexts": [],
     "held": [
      "mutex:Book.mu"
     ],
     "line": 19,
     "method": "Lock",
     "recv": "?",
     "rtype": "sync.Mutex",
     "status": "ext",
     "targets": [],
     "text": "b.mu.Lock()"
    },
    {
     "args": [],
     "argtexts": [],
     "held": [
      "mutex:Book.mu"
     ],
     "line": 20,
     "method": "Unlock",
     "recv": "?",
     "rtype": "sync.Mutex",
     "status": "ext",
     "targets": [],
     "text": "defer b.mu.Unlock()"
    }
   ],
   "class": "Book",
   "digest": "26a330fe5e6cf16b",
   "end": 22,
   "file": "book.go",
   "kind": "method",
   "module": "",
   "params": [],
   "public": true,
   "publishes_self": false,
   "q": "Book.Peek",
   "recv": "b",
   "returns_new": false,
   "returns_new_classes": [],
   "returns_self": false,
   "start": 18,
   "static": false,
   "synchronized": false,
   "throw_lines": [],
   "throws": [],
   "tries": []
  },
  {
   "abstract": false,
   "accesses": [
    {
     "construction": false,
     "final": false,
     "held": [
      "mutex:Book.mu"
     ],
     "line": 13,
     "recv": "?",
     "rw": "read",
     "state": "Book.mu",
     "static": false,
     "sync": false,
     "value": "?",
     "via": "attribute",
     "volatile": false
    },
    {
     "construction": false,
     "final": false,
     "held": [
      "mutex:Book.mu"
     ],
     "line": 14,
     "recv": "?",
     "rw": "read",
     "state": "Book.tally",
     "static": false,
     "sync": false,
     "value": "?",
     "via": "attribute",
     "volatile": false
    },
    {
     "construction": false,
     "final": false,
     "held": [
      "mutex:Book.mu"
     ],
     "line": 14,
     "recv": "?",
     "rw": "write",
     "state": "Book.tally",
     "static": false,
     "sync": false,
     "value": "?",
     "via": "attribute",
     "volatile": false
    },
    {
     "construction": false,
     "final": false,
     "held": [
      "mutex:Book.mu"
     ],
     "line": 15,
     "recv": "?",
     "rw": "read",
     "state": "Book.mu",
     "static": false,
     "sync": false,
     "value": "?",
     "via": "attribute",
     "volatile": false
    }
   ],
   "acquires": [
    {
     "end": 15,
     "line": 13,
     "lock": "mutex:Book.mu",
     "on": "mutex",
     "type": "mutex"
    }
   ],
   "anon_type": "",
   "calls": [
    {
     "args": [],
     "argtexts": [],
     "held": [
      "mutex:Book.mu"
     ],
     "line": 13,
     "method": "Lock",
     "recv": "?",
     "rtype": "sync.Mutex",
     "status": "ext",
     "targets": [],
     "text": "b.mu.Lock()"
    },
    {
     "args": [],
     "argtexts": [],
     "held": [
      "mutex:Book.mu"
     ],
     "line": 15,
     "method": "Unlock",
     "recv": "?",
     "rtype": "sync.Mutex",
     "status": "ext",
     "targets": [],
     "text": "b.mu.Unlock()"
    }
   ],
   "class": "Book",
   "digest": "3f56894713940b84",
   "end": 16,
   "file": "book.go",
   "kind": "method",
   "module": "",
   "params": [],
   "public": true,
   "publishes_self": false,
   "q": "Book.Stow",
   "recv": "b",
   "returns_new": false,
   "returns_new_classes": [],
   "returns_self": false,
   "start": 12,
   "static": false,
   "synchronized": false,
   "throw_lines": [],
   "throws": [],
   "tries": []
  },
  {
   "abstract": false,
   "accesses": [],
   "acquires": [],
   "anon_type": "",
   "calls": [
    {
     "args": [],
     "argtexts": [],
     "held": [],
     "line": 25,
     "method": "Stow",
     "recv": "?",
     "rtype": "",
     "status": "proj",
     "targets": [
      "Book.Stow"
     ],
     "text": "go b.Stow()"
    },
    {
     "args": [],
     "argtexts": [],
     "held": [],
     "line": 26,
     "method": "Stow",
     "recv": "?",
     "rtype": "",
     "status": "proj",
     "targets": [
      "Book.Stow"
     ],
     "text": "b.Stow()"
    }
   ],
   "class": "",
   "digest": "a6d6b4c47e3d80c3",
   "end": 27,
   "file": "book.go",
   "kind": "method",
   "module": "",
   "params": [
    "b"
   ],
   "public": true,
   "publishes_self": false,
   "q": "StowBoth",
   "recv": "",
   "returns_new": false,
   "returns_new_classes": [],
   "returns_self": false,
   "start": 24,
   "static": false,
   "synchronized": false,
   "throw_lines": [],
   "throws": [],
   "tries": []
  }
 ],
 "guards": {},
 "imports": {
  "book.go": [
   "sync"
  ]
 },
 "language": "go",
 "params": {},
 "returns": {},
 "starts": [
  {
   "api": "go",
   "executor": "",
   "file": "book.go",
   "function": "StowBoth",
   "kind": "thread",
   "line": 25,
   "targets": [
    "Book.Stow"
   ],
   "text": "go b.Stow()",
   "workers": null
  }
 ],
 "typed_args": [],
 "vars": [
  {
   "file": "book.go",
   "line": 5,
   "name": "total",
   "package": "",
   "public": false,
   "type": "int"
  }
 ]
}""",
    'node': r"""{
 "calls": {
  "external": 1,
  "resolved": 1,
  "unresolved": 0
 },
 "classes": [
  {
   "abstract": false,
   "bases": [],
   "digest": "8fbe1aa6b5324879",
   "end": 21,
   "fields": [
    {
     "assigned": [],
     "final": false,
     "init": "",
     "line": 16,
     "name": "count",
     "static": false,
     "type": "",
     "type_args": [],
     "volatile": false
    }
   ],
   "file": "book.js",
   "kind": "class",
   "lib_ancestors": [],
   "module": "book",
   "name": "book.Book",
   "public": true,
   "start": 14
  }
 ],
 "deferred": [],
 "destroys": [],
 "dxfacts_raw": 2,
 "error_files": [],
 "files": [
  {
   "error": null,
   "package": "",
   "path": "book.js"
  }
 ],
 "functions": [
  {
   "abstract": false,
   "accesses": [
    {
     "construction": false,
     "final": false,
     "held": [],
     "line": 29,
     "locks": [],
     "locks_with_entry": [],
     "recv": "?",
     "rw": "read",
     "state": "book.peek",
     "static": false,
     "sync": false,
     "value": "?",
     "via": "attribute",
     "volatile": false
    },
    {
     "construction": false,
     "final": false,
     "held": [],
     "line": 29,
     "locks": [],
     "locks_with_entry": [],
     "recv": "?",
     "rw": "read",
     "state": "book.start",
     "static": false,
     "sync": false,
     "value": "?",
     "via": "attribute",
     "volatile": false
    },
    {
     "construction": false,
     "final": false,
     "held": [],
     "line": 29,
     "locks": [],
     "locks_with_entry": [],
     "recv": "?",
     "rw": "read",
     "state": "book.stow",
     "static": false,
     "sync": false,
     "value": "?",
     "via": "attribute",
     "volatile": false
    }
   ],
   "acquires": [],
   "anon_type": null,
   "async": false,
   "awaits": [],
   "blocking": [],
   "blocks_via": [],
   "calls": [],
   "class": "",
   "deferred": false,
   "digest": "7ae18375bf5fc730",
   "end": 30,
   "entry_locks": [],
   "file": "book.js",
   "generator": false,
   "handoffs": [],
   "kind": "method",
   "module": "book",
   "params": [],
   "public": false,
   "publishes_self": false,
   "q": "book.$init",
   "recv": "",
   "returns_new": false,
   "returns_new_classes": [],
   "returns_self": false,
   "start": 1,
   "static": false,
   "switch_points": [],
   "synchronized": false,
   "throw_lines": [],
   "throws": false,
   "tries": []
  },
  {
   "abstract": false,
   "accesses": [
    {
     "construction": true,
     "final": false,
     "held": [],
     "line": 16,
     "locks": [],
     "locks_with_entry": [],
     "recv": "self",
     "rw": "write",
     "state": "book.Book.count",
     "static": false,
     "sync": false,
     "value": "?",
     "via": "attribute",
     "volatile": false
    }
   ],
   "acquires": [],
   "anon_type": null,
   "async": false,
   "awaits": [],
   "blocking": [],
   "blocks_via": [],
   "calls": [],
   "class": "book.Book",
   "deferred": false,
   "digest": "63caa6cf25fbb1f6",
   "end": 17,
   "entry_locks": [],
   "file": "book.js",
   "generator": false,
   "handoffs": [],
   "kind": "constructor",
   "module": "book",
   "params": [],
   "public": true,
   "publishes_self": false,
   "q": "book.Book.constructor",
   "recv": "",
   "returns_new": false,
   "returns_new_classes": [],
   "returns_self": false,
   "start": 15,
   "static": false,
   "switch_points": [],
   "synchronized": false,
   "throw_lines": [],
   "throws": false,
   "tries": []
  },
  {
   "abstract": false,
   "accesses": [
    {
     "construction": null,
     "final": false,
     "held": [],
     "line": 19,
     "locks": [],
     "locks_with_entry": [],
     "recv": "self",
     "rw": "write",
     "state": "book.Book.count",
     "static": false,
     "sync": false,
     "value": "?",
     "via": "attribute",
     "volatile": false
    }
   ],
   "acquires": [],
   "anon_type": null,
   "async": false,
   "awaits": [],
   "blocking": [],
   "blocks_via": [],
   "calls": [],
   "class": "book.Book",
   "deferred": false,
   "digest": "639a4a7c88cf3f37",
   "end": 20,
   "entry_locks": [],
   "file": "book.js",
   "generator": false,
   "handoffs": [],
   "kind": "method",
   "module": "book",
   "params": [],
   "public": true,
   "publishes_self": false,
   "q": "book.Book.mark",
   "recv": "",
   "returns_new": false,
   "returns_new_classes": [],
   "returns_self": false,
   "start": 18,
   "static": false,
   "switch_points": [],
   "synchronized": false,
   "throw_lines": [],
   "throws": false,
   "tries": []
  },
  {
   "abstract": false,
   "accesses": [
    {
     "construction": false,
     "final": false,
     "held": [],
     "line": 11,
     "locks": [],
     "locks_with_entry": [],
     "recv": "?",
     "rw": "read",
     "state": "book.shared",
     "static": false,
     "sync": false,
     "value": "?",
     "via": "attribute",
     "volatile": false
    },
    {
     "construction": false,
     "final": false,
     "held": [],
     "line": 11,
     "locks": [],
     "locks_with_entry": [],
     "recv": "?",
     "rw": "read",
     "state": "book.shared.tally",
     "static": false,
     "sync": false,
     "value": "?",
     "via": "attribute",
     "volatile": false
    }
   ],
   "acquires": [],
   "anon_type": null,
   "async": false,
   "awaits": [],
   "blocking": [],
   "blocks_via": [],
   "calls": [],
   "class": "",
   "deferred": false,
   "digest": "cd880516fb5ee403",
   "end": 12,
   "entry_locks": [],
   "file": "book.js",
   "generator": false,
   "handoffs": [],
   "kind": "method",
   "module": "book",
   "params": [],
   "public": true,
   "publishes_self": false,
   "q": "book.peek",
   "recv": "",
   "returns_new": false,
   "returns_new_classes": [],
   "returns_self": false,
   "start": 10,
   "static": false,
   "switch_points": [],
   "synchronized": false,
   "throw_lines": [],
   "throws": false,
   "tries": []
  },
  {
   "abstract": false,
   "accesses": [],
   "acquires": [],
   "anon_type": null,
   "async": false,
   "awaits": [],
   "blocking": [],
   "blocks_via": [],
   "calls": [
    {
     "args": [],
     "argtexts": [
      "1"
     ],
     "held": [],
     "line": 25,
     "method": "stow",
     "recv": "?",
     "rtype": "",
     "status": "proj",
     "targets": [
      "book.stow"
     ],
     "text": "stow(1)"
    },
    {
     "args": [],
     "argtexts": [
      "\"x\""
     ],
     "held": [],
     "line": 26,
     "method": "existsSync",
     "recv": "fs",
     "rtype": "",
     "status": "ext",
     "targets": [],
     "text": "fs.existsSync(\"x\")"
    }
   ],
   "class": "",
   "deferred": false,
   "digest": "430ce59c54351ee2",
   "end": 27,
   "entry_locks": [],
   "file": "book.js",
   "generator": false,
   "handoffs": [],
   "kind": "method",
   "module": "book",
   "params": [],
   "public": true,
   "publishes_self": false,
   "q": "book.start",
   "recv": "",
   "returns_new": false,
   "returns_new_classes": [],
   "returns_self": false,
   "start": 23,
   "static": false,
   "switch_points": [],
   "synchronized": false,
   "throw_lines": [],
   "throws": false,
   "tries": []
  },
  {
   "abstract": false,
   "accesses": [
    {
     "construction": false,
     "final": false,
     "held": [],
     "line": 7,
     "locks": [],
     "locks_with_entry": [],
     "recv": "?",
     "rw": "read",
     "state": "book.shared",
     "static": false,
     "sync": false,
     "value": "?",
     "via": "attribute",
     "volatile": false
    },
    {
     "construction": false,
     "final": false,
     "held": [],
     "line": 7,
     "locks": [],
     "locks_with_entry": [],
     "recv": "?",
     "rw": "read",
     "state": "book.shared.tally",
     "static": false,
     "sync": false,
     "value": "?",
     "via": "attribute",
     "volatile": false
    },
    {
     "construction": null,
     "final": false,
     "held": [],
     "line": 7,
     "locks": [],
     "locks_with_entry": [],
     "recv": "?",
     "rw": "write",
     "state": "book.shared.tally",
     "static": false,
     "sync": false,
     "value": "?",
     "via": "attribute",
     "volatile": false
    }
   ],
   "acquires": [],
   "anon_type": null,
   "async": false,
   "awaits": [],
   "blocking": [],
   "blocks_via": [],
   "calls": [],
   "class": "",
   "deferred": false,
   "digest": "a8b3c8a294f22083",
   "end": 8,
   "entry_locks": [],
   "file": "book.js",
   "generator": false,
   "handoffs": [],
   "kind": "method",
   "module": "book",
   "params": [
    "n"
   ],
   "public": true,
   "publishes_self": false,
   "q": "book.stow",
   "recv": "",
   "returns_new": false,
   "returns_new_classes": [],
   "returns_self": false,
   "start": 6,
   "static": false,
   "switch_points": [],
   "synchronized": false,
   "throw_lines": [],
   "throws": false,
   "tries": []
  }
 ],
 "guards": {
  "book.js": []
 },
 "imports": {
  "book.js": [
   "fs",
   "worker_threads"
  ]
 },
 "language": "node",
 "messages": {
  "channels": [],
  "handlers": [],
  "sends": []
 },
 "removals": [],
 "shared": {
  "allocs": [],
  "ops": [],
  "views": []
 },
 "starts": [
  {
   "api": "worker_threads.Worker",
   "entry": "./worker.js",
   "executor": "",
   "file": "book.js",
   "function": "book.start",
   "kind": "thread",
   "line": 24,
   "targets": [],
   "text": "new Worker(\"./worker.js\")",
   "worker": "w",
   "worker_data": {},
   "workers": 1
  }
 ],
 "tool": {
  "tree-sitter": "0.26.1",
  "tree-sitter-javascript": "0.25.0",
  "tree-sitter-typescript": "0.23.2"
 },
 "vars": [
  {
   "file": "book.js",
   "line": 2,
   "name": "book.Worker"
  },
  {
   "file": "book.js",
   "line": 1,
   "name": "book.fs"
  },
  {
   "file": "book.js",
   "line": 4,
   "name": "book.shared"
  }
 ]
}""",
    'lean': r"""{
 "classes": [
  {
   "abstract": false,
   "bases": [],
   "ctors": [],
   "digest": "12d718325fbc13eb",
   "end": 6,
   "fields": [],
   "file": "Book.lean",
   "kind": "struct",
   "lib_ancestors": [],
   "module": "Book",
   "name": "Quarry.Book",
   "public": true,
   "start": 5
  }
 ],
 "dxfacts_raw": 3,
 "files": [
  {
   "error": null,
   "package": "",
   "path": "Book.lean"
  }
 ],
 "functions": [
  {
   "accesses": [
    {
     "construction": false,
     "final": false,
     "held": [],
     "line": 9,
     "op": "r.get",
     "recv": "?",
     "rw": "read",
     "state": "VAR(r)",
     "static": false,
     "sync": false,
     "value": "?",
     "via": "attribute",
     "volatile": false
    },
    {
     "construction": false,
     "final": false,
     "held": [],
     "line": 10,
     "op": "r.set",
     "recv": "?",
     "rw": "write",
     "state": "VAR(r)",
     "static": false,
     "sync": false,
     "value": "?",
     "via": "attribute",
     "volatile": false
    }
   ],
   "acquires": [],
   "calls": [],
   "class": "",
   "digest": "8e890e75603df5d7",
   "end": 10,
   "file": "Book.lean",
   "kind": "method",
   "module": "Book",
   "public": true,
   "q": "Quarry.bump",
   "refs": [],
   "safety": "",
   "start": 8,
   "static": false,
   "synchronized": false,
   "type": ""
  },
  {
   "accesses": [
    {
     "construction": false,
     "final": false,
     "held": [],
     "line": 13,
     "op": "r.get",
     "recv": "?",
     "rw": "read",
     "state": "VAR(r)",
     "static": false,
     "sync": false,
     "value": "?",
     "via": "attribute",
     "volatile": false
    }
   ],
   "acquires": [],
   "calls": [],
   "class": "",
   "digest": "7aba8ace3ccb4a3c",
   "end": 13,
   "file": "Book.lean",
   "kind": "method",
   "module": "Book",
   "public": true,
   "q": "Quarry.readBack",
   "refs": [],
   "safety": "",
   "start": 12,
   "static": false,
   "synchronized": false,
   "type": ""
  },
  {
   "accesses": [],
   "acquires": [],
   "calls": [
    {
     "held": [],
     "line": 16,
     "status": "proj",
     "targets": [
      "Quarry.bump"
     ],
     "text": "Quarry.bump"
    },
    {
     "held": [],
     "line": 18,
     "status": "proj",
     "targets": [
      "Quarry.readBack"
     ],
     "text": "Quarry.readBack"
    }
   ],
   "class": "",
   "digest": "c05c99897dbeac18",
   "end": 18,
   "file": "Book.lean",
   "kind": "method",
   "module": "Book",
   "public": true,
   "q": "Quarry.startBoth",
   "refs": [
    "Quarry.bump",
    "Quarry.readBack"
   ],
   "safety": "",
   "start": 15,
   "static": false,
   "synchronized": false,
   "type": ""
  }
 ],
 "imports": {
  "Book.lean": [
   "Std.Data.HashMap"
  ]
 },
 "language": "lean",
 "lean_trust": {
  "axiom_users_spotted": [],
  "axioms_spotted": [],
  "extern_spotted": [],
  "grade": "weak",
  "native_spotted": [],
  "partial_spotted": [],
  "sorry_spotted": [],
  "sorry_trans_spotted": [],
  "unsafe_spotted": []
 },
 "limits": [
  "text-weak: names resolve by spelling (shadowing conflates, generated code invisible)",
  "text-weak: ref identity is the receiver-name spelling; joins are not rows; `variable` Ref binders apply file-wide; Ref types with parentheses are missed in `(...)` binders only",
  "text-weak: trust lists spot words (never absence); sorry outside named declarations is unattributed, no transitive users",
  "text-weak: nested where-definitions are missed; lines with antiquotations (`$x`, `$(...)`) are skipped as macro templates; string interpolation with quotes may mis-split spans",
  "text-weak: same-name declarations across files shadow (last file wins); shadowed rows counted",
  "text-weak: spawn targets resolve to the action head on the same line (closures miss)",
  "text-weak: calls/accesses/spawns come from named declaration spans only; anonymous blocks, metacommands and `#...` lines contribute trust spots, not edges"
 ],
 "provenance": {
  "reader": "lean-text"
 },
 "starts": [
  {
   "api": "task",
   "executor": "",
   "file": "Book.lean",
   "function": "Quarry.startBoth",
   "kind": "thread",
   "line": 16,
   "targets": [
    "Quarry.bump"
   ],
   "text": "IO.asTask",
   "workers": null
  }
 ],
 "stats": {
  "anonymous_skipped": 0,
  "decls": 4,
  "files": 1,
  "sorry_word_shadowed": false,
  "weak_receiverless_ops": 0,
  "weak_untargeted_starts": 0
 }
}""",
    'python': r"""{
 "calls": {
  "external": 5,
  "resolved": 0,
  "top_unresolved": [],
  "unresolved": 0
 },
 "classes": [
  {
   "bases": [],
   "digest": "518f4420edd594df",
   "end": 21,
   "file": "book.py",
   "name": "book.Book",
   "public": true,
   "start": 4
  }
 ],
 "dxfacts_raw": 2,
 "env": {
  "interpreter": "@INTERP@",
  "runtime": "cpython-gil",
  "switch_analysis": "bytecode of this interpreter (CPython 3.12-3.14 rules from dxshim.gil); GIL verdicts are for the interpreter whose bytecode was read (@INTERP@) and may differ on other Python versions, whose switch points differ (iterating a WeakSet snapshots it in one C call on 3.14 but is a Python loop with back-edges on 3.9)"
 },
 "files": [
  {
   "package": "book",
   "path": "book.py"
  }
 ],
 "functions": [
  {
   "accesses": [
    {
     "construction": true,
     "held": [],
     "line": 6,
     "locks_with_entry": [],
     "name": "",
     "recv": "",
     "rw": "write",
     "state": "book.Book.tally",
     "via": "construction"
    },
    {
     "construction": true,
     "held": [],
     "line": 7,
     "locks_with_entry": [],
     "name": "",
     "recv": "",
     "rw": "write",
     "state": "book.Book.lock",
     "via": "construction"
    }
   ],
   "acquires": [],
   "async": false,
   "blocking": [],
   "blocks_via": [],
   "calls": [
    {
     "held": [],
     "line": 7,
     "method": "",
     "recv": "",
     "rtype": "",
     "status": "ext",
     "targets": [],
     "text": "threading.Lock"
    }
   ],
   "class": "",
   "digest": "85ab42ff8d395765",
   "end": 7,
   "entry_locks": [],
   "file": "book.py",
   "handoffs": [],
   "kind": "method",
   "process_shared": [],
   "public": true,
   "q": "book.Book.__init__",
   "start": 5,
   "start_shared": [],
   "switch_points": [
    [
     5,
     "RESUME"
    ],
    [
     7,
     "call threading.Lock"
    ]
   ]
  },
  {
   "accesses": [
    {
     "construction": false,
     "held": [],
     "line": 17,
     "locks_with_entry": [],
     "name": "",
     "recv": "",
     "rw": "read",
     "state": "book.Book.lock",
     "via": "attribute"
    },
    {
     "construction": false,
     "held": [
      "book.Book.lock"
     ],
     "line": 19,
     "locks_with_entry": [
      "book.Book.lock"
     ],
     "name": "",
     "recv": "",
     "rw": "read",
     "state": "book.Book.tally",
     "via": "attribute"
    },
    {
     "construction": false,
     "held": [
      "book.Book.lock"
     ],
     "line": 21,
     "locks_with_entry": [
      "book.Book.lock"
     ],
     "name": "",
     "recv": "",
     "rw": "read",
     "state": "book.Book.lock",
     "via": "attribute"
    }
   ],
   "acquires": [
    {
     "held": [],
     "line": 17,
     "lock": "book.Book.lock",
     "try": false
    }
   ],
   "async": false,
   "blocking": [
    {
     "call": "self.lock.acquire",
     "confidence": "type",
     "line": 17,
     "locks": [],
     "on": "Lock",
     "op": "acquire",
     "timeout": false,
     "via": "",
     "waits_on": []
    }
   ],
   "blocks_via": [],
   "calls": [
    {
     "held": [],
     "line": 17,
     "method": "",
     "recv": "",
     "rtype": "",
     "status": "ext",
     "targets": [],
     "text": "self.lock.acquire"
    },
    {
     "held": [
      "book.Book.lock"
     ],
     "line": 21,
     "method": "",
     "recv": "",
     "rtype": "",
     "status": "ext",
     "targets": [],
     "text": "self.lock.release"
    }
   ],
   "class": "",
   "digest": "32c981a8474c042e",
   "end": 21,
   "entry_locks": [],
   "file": "book.py",
   "handoffs": [],
   "kind": "method",
   "process_shared": [],
   "public": true,
   "q": "book.Book.peek",
   "start": 16,
   "start_shared": [],
   "switch_points": [
    [
     16,
     "RESUME"
    ],
    [
     17,
     "call self.lock.acquire"
    ],
    [
     21,
     "call self.lock.release"
    ]
   ]
  },
  {
   "accesses": [
    {
     "construction": false,
     "held": [],
     "line": 10,
     "locks_with_entry": [],
     "name": "",
     "recv": "",
     "rw": "read",
     "state": "book.Book.lock",
     "via": "attribute"
    },
    {
     "construction": false,
     "held": [
      "book.Book.lock"
     ],
     "line": 12,
     "locks_with_entry": [
      "book.Book.lock"
     ],
     "name": "",
     "recv": "",
     "rw": "read",
     "state": "book.Book.tally",
     "via": "attribute"
    },
    {
     "construction": false,
     "held": [
      "book.Book.lock"
     ],
     "line": 12,
     "locks_with_entry": [
      "book.Book.lock"
     ],
     "name": "",
     "recv": "",
     "rw": "write",
     "state": "book.Book.tally",
     "via": "attribute"
    },
    {
     "construction": false,
     "held": [
      "book.Book.lock"
     ],
     "line": 14,
     "locks_with_entry": [
      "book.Book.lock"
     ],
     "name": "",
     "recv": "",
     "rw": "read",
     "state": "book.Book.lock",
     "via": "attribute"
    }
   ],
   "acquires": [
    {
     "held": [],
     "line": 10,
     "lock": "book.Book.lock",
     "try": false
    }
   ],
   "async": false,
   "blocking": [
    {
     "call": "self.lock.acquire",
     "confidence": "type",
     "line": 10,
     "locks": [],
     "on": "Lock",
     "op": "acquire",
     "timeout": false,
     "via": "",
     "waits_on": []
    }
   ],
   "blocks_via": [],
   "calls": [
    {
     "held": [],
     "line": 10,
     "method": "",
     "recv": "",
     "rtype": "",
     "status": "ext",
     "targets": [],
     "text": "self.lock.acquire"
    },
    {
     "held": [
      "book.Book.lock"
     ],
     "line": 14,
     "method": "",
     "recv": "",
     "rtype": "",
     "status": "ext",
     "targets": [],
     "text": "self.lock.release"
    }
   ],
   "class": "",
   "digest": "bdc183f56315044e",
   "end": 14,
   "entry_locks": [],
   "file": "book.py",
   "handoffs": [],
   "kind": "method",
   "process_shared": [],
   "public": true,
   "q": "book.Book.stow",
   "start": 9,
   "start_shared": [],
   "switch_points": [
    [
     9,
     "RESUME"
    ],
    [
     10,
     "call self.lock.acquire"
    ],
    [
     14,
     "call self.lock.release"
    ]
   ]
  }
 ],
 "imports": {},
 "index": {
  "absolute_import": {
   "__set": []
  },
  "bundles": [
   {
    "__tuple": [
     "book"
    ]
   }
  ],
  "django_models": {},
  "dotted": {
   "book.py": "book"
  },
  "external": {
   "book": []
  },
  "imports": {
   "book": []
  },
  "members": {
   "book.Book.__init__.self": {
    "__t": "Symbol",
    "digest": "06c604b332b386b6",
    "end": 5,
    "file": "book.py",
    "kind": "local",
    "module": "book",
    "name": "book.Book.__init__.self",
    "start": 5
   },
   "book.Book.lock": {
    "__t": "Symbol",
    "digest": "511261051479ec7c",
    "end": 7,
    "file": "book.py",
    "kind": "attribute",
    "module": "book",
    "name": "book.Book.lock",
    "start": 7
   },
   "book.Book.peek.self": {
    "__t": "Symbol",
    "digest": "06c604b332b386b6",
    "end": 16,
    "file": "book.py",
    "kind": "local",
    "module": "book",
    "name": "book.Book.peek.self",
    "start": 16
   },
   "book.Book.stow.self": {
    "__t": "Symbol",
    "digest": "06c604b332b386b6",
    "end": 9,
    "file": "book.py",
    "kind": "local",
    "module": "book",
    "name": "book.Book.stow.self",
    "start": 9
   },
   "book.Book.tally": {
    "__t": "Symbol",
    "digest": "095a0600764b74d6",
    "end": 12,
    "file": "book.py",
    "kind": "attribute",
    "module": "book",
    "name": "book.Book.tally",
    "start": 6
   }
  },
  "modules": {
   "book": {
    "__t": "Module",
    "exported": [
     "book.Book.peek",
     "book.Book.stow"
    ],
    "files": [
     "book.py"
    ],
    "name": "book",
    "path": "book.py"
   }
  },
  "py2_files": {},
  "py2_texts": {},
  "sites": [
   {
    "__t": "Site",
    "file": "book.py",
    "function": "book.Book.__init__",
    "kind": "lock",
    "line": 7,
    "module": "book",
    "note": "in-process",
    "target": "threading.Lock"
   }
  ],
  "sqla_models": {},
  "symbols": {
   "book": {
    "__t": "Symbol",
    "digest": "0b7ff787f7f9b6e9",
    "end": 21,
    "file": "book.py",
    "kind": "module",
    "module": "book",
    "name": "book",
    "start": 1
   },
   "book.Book": {
    "__t": "Symbol",
    "digest": "518f4420edd594df",
    "end": 21,
    "file": "book.py",
    "kind": "class",
    "module": "book",
    "name": "book.Book",
    "start": 4
   },
   "book.Book.__init__": {
    "__t": "Symbol",
    "digest": "85ab42ff8d395765",
    "end": 7,
    "file": "book.py",
    "kind": "method",
    "module": "book",
    "name": "book.Book.__init__",
    "start": 5
   },
   "book.Book.peek": {
    "__t": "Symbol",
    "digest": "32c981a8474c042e",
    "end": 21,
    "file": "book.py",
    "kind": "method",
    "module": "book",
    "name": "book.Book.peek",
    "start": 16
   },
   "book.Book.stow": {
    "__t": "Symbol",
    "digest": "bdc183f56315044e",
    "end": 14,
    "file": "book.py",
    "kind": "method",
    "module": "book",
    "name": "book.Book.stow",
    "start": 9
   }
  }
 },
 "language": "python",
 "placed": {
  "asyncio_only": false,
  "calls": {
   "external": 5,
   "resolved": 0,
   "top_unresolved": [],
   "unresolved": 0
  },
  "candidates": [],
  "contexts": [
   {
    "__t": "Context",
    "entries": [
     "book.Book.__init__",
     "book.Book.peek",
     "book.Book.stow"
    ],
    "evidence": [
     "every public function and method: the user's threads may call it"
    ],
    "handoff": "",
    "id": "caller",
    "kind": "caller",
    "loop_thread": false,
    "model": "threads",
    "note": "whether one object is shared between caller threads is not known statically",
    "origin": "",
    "reach": 3,
    "workers": null
   }
  ],
  "ctypes_targets": {},
  "deployment": {},
  "derived": {
   "blocking": {
    "book.Book.peek": [
     {
      "call": "self.lock.acquire",
      "confidence": "type",
      "line": 17,
      "locks": [],
      "on": "Lock",
      "op": "acquire",
      "timeout": false,
      "via": "",
      "waits_on": []
     }
    ],
    "book.Book.stow": [
     {
      "call": "self.lock.acquire",
      "confidence": "type",
      "line": 10,
      "locks": [],
      "on": "Lock",
      "op": "acquire",
      "timeout": false,
      "via": "",
      "waits_on": []
     }
    ]
   },
   "blocking_transitive": {
    "book.Book.peek": [
     {
      "call": "self.lock.acquire",
      "confidence": "type",
      "line": 17,
      "locks": [],
      "on": "Lock",
      "op": "acquire",
      "timeout": false,
      "via": "",
      "waits_on": []
     }
    ],
    "book.Book.stow": [
     {
      "call": "self.lock.acquire",
      "confidence": "type",
      "line": 10,
      "locks": [],
      "on": "Lock",
      "op": "acquire",
      "timeout": false,
      "via": "",
      "waits_on": []
     }
    ]
   },
   "canon": {},
   "containers": [],
   "contexts": [
    {
     "__t": "Context",
     "entries": [
      "book.Book.__init__",
      "book.Book.peek",
      "book.Book.stow"
     ],
     "evidence": [
      "every public function and method: the user's threads may call it"
     ],
     "handoff": "",
     "id": "caller",
     "kind": "caller",
     "loop_thread": false,
     "model": "threads",
     "note": "whether one object is shared between caller threads is not known statically",
     "origin": "",
     "reach": 3,
     "workers": null
    }
   ],
   "docstring_claims": {},
   "function_contexts": {
    "book.Book.__init__": [
     "caller"
    ],
    "book.Book.peek": [
     "caller"
    ],
    "book.Book.stow": [
     "caller"
    ]
   },
   "handoffs": {},
   "intent": {
    "book.Book": "book.Book.__init__ stores a threading.Lock() in an attribute"
   },
   "mro": {
    "book.Book": [
     "book.Book"
    ]
   },
   "preconditions": {},
   "structural": [],
   "subclasses": {
    "book.Book": []
   },
   "usage": {
    "book.Book": {
     "classes": [
      "book.Book"
     ],
     "close_methods": [],
     "entries": [
      "book.Book.__init__",
      "book.Book.peek",
      "book.Book.stow"
     ],
     "exported": false,
     "file": "book.py",
     "loops": [],
     "modules": [
      "book"
     ],
     "user_reach": {
      "book.Book.peek": "book.Book.peek",
      "book.Book.stow": "book.Book.stow"
     }
    }
   }
  },
  "loop_candidates": [],
  "may_aliases": {},
  "patterns": [],
  "process_contexts": [],
  "process_facts": {},
  "processes": {},
  "project_loops": {},
  "question_subjects": {},
  "questions": [],
  "risk": [
   {
    "changes": null,
    "module": "book",
    "reasons": {
     "lock": 1
    },
    "score": 1,
    "structural_score": 1
   }
  ],
  "script_files": [],
  "signal_facts": {},
  "state_aliases": {},
  "unresolved_accesses": 0
 },
 "starts": [],
 "typed_args": []
}""",
}


def _interpreter() -> str:
    return f"{sys.implementation.name} {sys.version.split()[0]}"


def _expected_text(lang: str) -> str:
    text = RECORDED[lang]
    if lang == "python":
        text = text.replace("@INTERP@", _interpreter())
    return text


def _canonical(doc: dict) -> str:
    return json.dumps(doc, sort_keys=True, indent=1)


def _materialize(lang: str, base: Path) -> Path:
    root = base / lang
    for rel, text in FIXTURES[lang].items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return root


def _extract_raw(lang: str, root: Path, module=None):
    if lang == "java":
        from deixon_engine.index import java

        return (module or java).extract(root, java.JAR)
    if lang == "go":
        from deixon_engine.index import go

        return (module or go).extract(root)
    if lang == "node":
        from deixon_engine.index import node_extract

        return (module or node_extract).extract_tree(root)
    if lang == "lean":
        from deixon_engine.index import lean

        return (module or lean).extract(root)
    if lang == "python":
        from deixon_engine.facts import pyemit

        return (module or pyemit).emit(root)
    raise KeyError(lang)


# --------------------------------------------------------------------------- the two checks

def _check_bytes(lang: str, raw: dict, recorded_text: str | None = None) -> None:
    """Canonical byte equality against the hand-recorded raw document."""
    want = recorded_text if recorded_text is not None else _expected_text(lang)
    got = _canonical(raw)
    if got == want:
        return
    got_lines, want_lines = got.splitlines(), want.splitlines()
    for n, (g, w) in enumerate(zip(got_lines, want_lines), 1):
        if g != w:
            raise AssertionError(
                f"{lang}: extractor output differs from the recorded raw document at line {n}: "
                f"got {g!r}, recorded {w!r}")
    raise AssertionError(
        f"{lang}: extractor output differs from the recorded raw document in length: "
        f"got {len(got_lines)} lines, recorded {len(want_lines)}")


def _check_source_anchors(lang: str, doc: dict) -> None:
    """Every recorded row must point at the constructed fixture source that produced it."""
    sources = FIXTURES[lang]
    lines = {rel: text.splitlines() for rel, text in sources.items()}

    def fail(what: str) -> None:
        raise AssertionError(f"{lang}: source anchor: {what}")

    def src_line(rel: str, n: int, what: str) -> str:
        if rel not in lines:
            fail(f"{what} names unknown file {rel!r}")
        if not 1 <= n <= len(lines[rel]):
            fail(f"{what} line {n} is outside {rel} ({len(lines[rel])} lines)")
        return lines[rel][n - 1]

    def leaf(q: str) -> str:
        return q.rsplit(".", 1)[-1]

    if doc.get("language") != lang:
        fail(f"language {doc.get('language')!r} is not {lang!r}")
    if doc.get("dxfacts_raw") != RAW_VERSION[lang]:
        fail(f"dxfacts_raw {doc.get('dxfacts_raw')!r} is not {RAW_VERSION[lang]!r}")
    for fam in NONEMPTY_FAMILIES[lang]:
        if not doc.get(fam):
            fail(f"row family {fam} is empty")

    expected_paths = sorted(rel for rel in sources if rel.endswith(SOURCE_SUFFIXES[lang]))
    paths = sorted(f["path"] for f in doc["files"])
    if paths != expected_paths:
        fail(f"files rows {paths} != fixture files {expected_paths}")
    for f in doc["files"]:
        if f.get("error") is not None:
            fail(f"files row {f['path']!r} carries error {f.get('error')!r}")
        if f["path"].startswith("/") or ".." in f["path"].split("/"):
            fail(f"files row {f['path']!r} is not a relative path")

    for rel, imps in doc.get("imports", {}).items():
        for imp in imps:
            if imp not in sources[rel]:
                fail(f"import {imp!r} does not appear in {rel}")

    for fn in doc.get("functions", []):
        rel, start, end = fn["file"], fn["start"], fn["end"]
        if rel not in lines:
            fail(f"function {fn['q']} names unknown file {rel!r}")
        lf = leaf(fn["q"])
        pad = 1 if lang == "node" and lf == "$init" else 0
        if not 1 <= start <= end <= len(lines[rel]) + pad:
            fail(f"function {fn['q']} span {start}-{end} is outside {rel}")
        if lang == "node" and lf == "$init":
            if start != 1:
                fail(f"$init starts at line {start}, not 1")
            continue
        line = src_line(rel, start, f"function {fn['q']}")
        if lang == "java" and lf == "<init>":
            cls = fn["class"].rsplit(".", 1)[-1]
            if not any(cls in ln for ln in lines[rel][start - 1:end]):
                fail(f"constructor {fn['q']} span {start}-{end} has no class name {cls!r}")
        else:
            if lf not in line:
                fail(f"function {fn['q']} start line {line!r} lacks {lf!r}")
            if lang in FUNCTION_KEYWORD and FUNCTION_KEYWORD[lang] not in line:
                fail(f"function {fn['q']} line {line!r} lacks {FUNCTION_KEYWORD[lang]!r}")
            if lang == "node" and not ("function " in line or lf + "(" in line.replace(" ", "")
                                       or lf == "constructor"):
                fail(f"function {fn['q']} line {line!r} is not its declaration")
        for a in fn.get("accesses", []):
            aline = src_line(rel, a["line"], f"access by {fn['q']}")
            sym = a["state"].rsplit(".", 1)[-1]
            if lang == "lean" and sym.startswith("VAR(") and sym.endswith(")"):
                sym = sym[4:-1]
            if sym not in aline:
                fail(f"access {a['state']} ({a['rw']}) line {a['line']} {aline!r} lacks {sym!r}")
            if a["rw"] not in ("read", "write"):
                fail(f"access {a['state']} has rw {a['rw']!r}")
        for c in fn.get("calls", []):
            cline = src_line(rel, c["line"], f"call by {fn['q']}")
            token = c.get("text", "").split("(")[0].strip().rsplit(".", 1)[-1]
            if not token or token not in cline:
                fail(f"call {c.get('text')!r} line {c['line']} {cline!r} lacks {token!r}")
        for acq in fn.get("acquires", []):
            qline = src_line(rel, acq["line"], f"acquire by {fn['q']}")
            lk = acq["lock"].rsplit(".", 1)[-1].rsplit(":", 1)[-1]
            if lk not in qline:
                fail(f"acquire lock {acq['lock']!r} line {qline!r} lacks {lk!r}")
            marker = {"java": "synchronized", "go": ".Lock()", "python": "acquire"}.get(lang)
            if marker is not None and marker not in qline:
                fail(f"acquire line {qline!r} lacks {marker!r}")

    for c in doc.get("classes", []):
        rel = c["file"]
        cline = src_line(rel, c["start"], f"class {c['name']}")
        lf = leaf(c["name"])
        if lf not in cline:
            fail(f"class {c['name']} start line {cline!r} lacks {lf!r}")
        if lang in CLASS_KIND:
            if c.get("kind") != CLASS_KIND[lang]:
                fail(f"class {c['name']} kind {c.get('kind')!r} is not {CLASS_KIND[lang]!r}")
            if CLASS_KIND[lang] not in cline:
                fail(f"class {c['name']} line {cline!r} lacks {CLASS_KIND[lang]!r}")
        elif "class " not in cline:
            fail(f"class {c['name']} line {cline!r} lacks 'class'")
        for field in c.get("fields", []):
            fline = src_line(rel, field["line"], f"field {field['name']} of {c['name']}")
            if leaf(field["name"]) not in fline:
                fail(f"field {field['name']} line {fline!r} lacks its name")

    for s in doc.get("starts", []):
        sline = src_line(s["file"], s["line"], f"start by {s['function']}")
        marker = START_MARKER[lang]
        if marker not in sline:
            fail(f"start line {sline!r} lacks {marker!r}")
        for t in s.get("targets", []):
            if leaf(t) not in sline:
                fail(f"start target {t!r} is not on line {sline!r}")

    for v in doc.get("vars", []):
        vline = src_line(v["file"], v["line"], f"var {v['name']}")
        if leaf(v["name"]) not in vline:
            fail(f"var {v['name']} line {vline!r} lacks its name")

    if not any(f.get("accesses") for f in doc["functions"]):
        fail("no access rows")
    if not any(f.get("calls") for f in doc["functions"]):
        fail("no call rows")
    if lang in ("java", "go", "python") and not any(f.get("acquires") for f in doc["functions"]):
        fail("no acquire rows")


def _check(lang: str, raw: dict, recorded_text: str | None = None) -> None:
    text = recorded_text if recorded_text is not None else _expected_text(lang)
    _check_bytes(lang, raw, text)
    _check_source_anchors(lang, json.loads(text))


# --------------------------------------------------------------------------- the tests

@pytest.fixture(autouse=True)
def _isolated_extractors(monkeypatch):
    for var in ("DX_JAVA_CACHE", "DX_GO_CACHE", "DX_NODE_CACHE", "DX_LEAN_CACHE"):
        monkeypatch.setenv(var, "0")
    for var in ("DX_JAVA_EXTRACT_JAR", "DX_GO_EXTRACT", "DX_LEAN_EXTRACT"):
        monkeypatch.delenv(var, raising=False)


@pytest.mark.parametrize("lang", sorted(FIXTURES))
def test_extractor_output_matches_the_recorded_raw_document(lang, tmp_path):
    root = _materialize(lang, tmp_path)
    _check(lang, _extract_raw(lang, root))


@pytest.mark.parametrize("lang", sorted(FIXTURES))
def test_recorded_raw_document_matches_the_constructed_source(lang):
    _check_source_anchors(lang, json.loads(_expected_text(lang)))


# --------------------------------------------------------------------------- rule 12: the rows

@dataclass(frozen=True)
class Mutation:
    module: str
    old: str
    new: str
    lang: str
    test: str
    recorded_old: str = ""
    recorded_new: str = ""
    note: str = ""


#: One row per raw row family, plus the row that moves the extractor and the recorded document
#: together.  Each ``old`` is asserted to occur exactly once in the shipped module it patches
#: (and ``recorded_old`` exactly once in the recorded document); the probe first passes on the
#: healthy extractor and then must raise AssertionError on a copy of the patched module.
MUTATIONS = {
    "extractor-and-recorded-raw-moved-together": Mutation(
        module="deixon_engine.index.node_extract",
        old='        return {"api": api, "kind": kind, "file": self.rel, "function": f["q"], "line": line,\n'
            '                "entry": entry, "worker_data": worker_data, "worker": worker, "executor": "",\n',
        new='        return {"api": api, "kind": kind, "file": self.rel, "function": f["q"], "line": line + 1,\n'
            '                "entry": entry, "worker_data": worker_data, "worker": worker, "executor": "",\n',
        lang="node",
        test="test_recorded_raw_document_matches_the_constructed_source",
        recorded_old='   "function": "book.start",\n   "kind": "thread",\n   "line": 24,\n',
        recorded_new='   "function": "book.start",\n   "kind": "thread",\n   "line": 25,\n',
        note="the start row's line moves in the extractor and the recorded raw together; the source anchor catches it",
    ),
    "files-rows-dropped": Mutation(
        module="deixon_engine.index.node_extract",
        old='"files": [{"path": rel, "package": _pkg_of(rel), "error": None} for rel in sorted(files)],',
        new='"files": [],',
        lang="node",
        test="test_extractor_output_matches_the_recorded_raw_document",
        note="the Node extractor emits no files rows",
    ),
    "classes-rows-dropped": Mutation(
        module="deixon_engine.index.node_extract",
        old='"functions": functions, "classes": classes, "starts": starts, "vars": varrows,',
        new='"functions": functions, "classes": [], "starts": starts, "vars": varrows,',
        lang="node",
        test="test_extractor_output_matches_the_recorded_raw_document",
        note="the Node extractor emits no classes rows",
    ),
    "functions-rows-dropped": Mutation(
        module="deixon_engine.index.node_extract",
        old="functions.append(f.fn_row(g))",
        new="pass  # mutation: function rows dropped",
        lang="node",
        test="test_extractor_output_matches_the_recorded_raw_document",
        note="the Node extractor emits no function rows",
    ),
    "calls-rows-dropped": Mutation(
        module="deixon_engine.index.node_extract",
        old='"calls": f.get("calls", []), "accesses": f.get("accesses", []), "acquires": [],',
        new='"calls": [], "accesses": f.get("accesses", []), "acquires": [],',
        lang="node",
        test="test_extractor_output_matches_the_recorded_raw_document",
        note="the Node function rows drop their call rows",
    ),
    "accesses-rows-dropped": Mutation(
        module="deixon_engine.index.node_extract",
        old='"accesses": f.get("accesses", []), "acquires": [],',
        new='"accesses": [], "acquires": [],',
        lang="node",
        test="test_extractor_output_matches_the_recorded_raw_document",
        note="the Node function rows drop their access rows",
    ),
    "acquires-rows-dropped": Mutation(
        module="deixon_engine.facts.pyemit",
        old='"acquires": [dict(x) for x in d["acquires"]],',
        new='"acquires": [],',
        lang="python",
        test="test_extractor_output_matches_the_recorded_raw_document",
        note="the Python raw emitter drops its acquire rows",
    ),
    "starts-rows-dropped": Mutation(
        module="deixon_engine.index.node_extract",
        old="starts.extend(f.starts)",
        new="starts.extend([])  # mutation: start rows dropped",
        lang="node",
        test="test_extractor_output_matches_the_recorded_raw_document",
        note="the Node extractor emits no start rows",
    ),
    "imports-rows-dropped": Mutation(
        module="deixon_engine.index.node_extract",
        old='imports[rel] = sorted({im["source"] for im in f.imports})',
        new="imports[rel] = []  # mutation: import rows dropped",
        lang="node",
        test="test_extractor_output_matches_the_recorded_raw_document",
        note="the Node extractor emits no import rows",
    ),
    "vars-rows-dropped": Mutation(
        module="deixon_engine.index.node_extract",
        old='varrows.append({"name": f"{f.module}.{nm}", "file": rel, "line": ln})',
        new="pass  # mutation: var rows dropped",
        lang="node",
        test="test_extractor_output_matches_the_recorded_raw_document",
        note="the Node extractor emits no var rows",
    ),
}

_SERIAL = itertools.count()


def _load_mutant(module_name: str, source_text: str, workspace: Path):
    """Import ``source_text`` as a sibling of ``module_name`` under a unique name, so relative
    imports resolve against the real package and nothing reloads the shipped module."""
    package, _dot, leaf = module_name.rpartition(".")
    unique = f"{package}._{leaf}_mutant_{next(_SERIAL)}"
    folder = workspace / "mutants"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{unique.rpartition('.')[2]}.py"
    path.write_text(source_text, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(unique, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[unique] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(unique, None)
        raise
    finally:
        path.unlink(missing_ok=True)
    return module


def test_mutation_table_covers_the_row_families_and_names_its_tests():
    expected = {
        "extractor-and-recorded-raw-moved-together",
        "files-rows-dropped", "classes-rows-dropped", "functions-rows-dropped",
        "calls-rows-dropped", "accesses-rows-dropped", "acquires-rows-dropped",
        "starts-rows-dropped", "imports-rows-dropped", "vars-rows-dropped",
    }
    assert set(MUTATIONS) == expected
    for name, row in MUTATIONS.items():
        assert row.test in globals() and callable(globals()[row.test]), (
            f"{name}: names a test this module does not define: {row.test}")
        source = Path(importlib.import_module(row.module).__file__).read_text(encoding="utf-8")
        assert source.count(row.old) == 1, (
            f"{name}: old text matches {source.count(row.old)} times in {row.module}, not once")
        if row.recorded_old:
            assert RECORDED[row.lang].count(row.recorded_old) == 1, (
                f"{name}: recorded anchor matches {RECORDED[row.lang].count(row.recorded_old)} times, not once")


def _measure(name: str, row: Mutation, workspace: Path) -> None:
    source_path = Path(importlib.import_module(row.module).__file__)
    source = source_path.read_text(encoding="utf-8")
    matches = source.count(row.old)
    assert matches == 1, f"{name}: old text matches {row.module} {matches} times, not once"
    root = _materialize(row.lang, workspace / "fixture")

    healthy = importlib.import_module(row.module)
    healthy_raw = _extract_raw(row.lang, root, module=healthy)
    _check(row.lang, healthy_raw)

    mutant = _load_mutant(row.module, source.replace(row.old, row.new, 1), workspace)
    try:
        mutant_raw = _extract_raw(row.lang, root, module=mutant)
        recorded = _expected_text(row.lang)
        if row.recorded_old:
            moved = recorded.replace(row.recorded_old, row.recorded_new, 1)
            _check_bytes(row.lang, mutant_raw, moved)      # the pair moved together: equality still passes
            with pytest.raises(AssertionError) as caught:
                _check_source_anchors(row.lang, json.loads(moved))
            assert "source anchor" in str(caught.value), f"{name}: failed at the wrong assertion: {caught.value}"
        else:
            with pytest.raises(AssertionError) as caught:
                _check_bytes(row.lang, mutant_raw, recorded)
            assert "recorded raw" in str(caught.value), f"{name}: failed at the wrong assertion: {caught.value}"
    finally:
        sys.modules.pop(getattr(mutant, "__name__", ""), None)


@pytest.mark.parametrize("name", sorted(MUTATIONS))
def test_every_mutation_row_bites(name, tmp_path):
    _measure(name, MUTATIONS[name], tmp_path / name)
