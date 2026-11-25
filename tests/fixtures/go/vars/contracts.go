package main

// SafeCache is safe for concurrent use.
type SafeCache struct {
	items map[string]string
}

// LooseCache is not thread-safe: callers must serialize access.
type LooseCache struct {
	items map[string]string
}

// Padded must not be copied after first use.
type Padded struct {
	x [8]int64
}

// Poll is safe for concurrent use.
func Poll() int {
	return 0
}

// Drain must not be called concurrently.
func Drain() {
}
