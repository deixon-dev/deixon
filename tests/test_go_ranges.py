"""Parser-light Go func/method ranges (``index/go_ranges.py``); no toolchain needed."""

from __future__ import annotations

from deixon_engine.index.go_ranges import go_ranges

SRC = '''package x

import "sync"

// Add one.
func Inc(n int) int {
	return n + 1
}

type Counter struct {
	mu sync.Mutex
	n  int
}

func (c *Counter) Inc() {
	c.mu.Lock()
	c.n++
	c.mu.Unlock()
}

func (c *Counter) Get() int { return c.n }

var f = func() {
	inner()
}

type T[P any] struct{ v P }

func Map[T any](s []T) []T {
	out := make([]T, 0)
	for _, v := range s {
		out = append(out, v)
	}
	return out
}
'''
# line 1 is `package x`; braces inside strings/comments must not count.
TRICKY = 'package x\n\nvar s = "{"\nvar r = `}`\n// }\n/* { */\nfunc F() {\n\t_ = s\n}\n'


def test_funcs_methods_and_generics_with_exact_spans():
    assert go_ranges(SRC) == [
        (6, 8, "Inc"),
        (15, 19, "Counter.Inc"),
        (21, 21, "Counter.Get"),
        (29, 35, "Map"),
    ]


def test_braces_in_strings_comments_and_raw_literals_do_not_count():
    assert go_ranges(TRICKY) == [(7, 9, "F")]


def test_pointer_and_generic_receivers_strip_to_the_type():
    src = "package x\n\ntype S[P any] struct{}\n\nfunc (s *S[int]) M() {\n}\n"
    assert go_ranges(src) == [(5, 6, "S.M")]
