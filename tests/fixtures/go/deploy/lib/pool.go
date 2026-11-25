// Package dlib is a tiny library: exported pool, constructor, closer.
package dlib

import "sync"

// Pool hands out workers.
type Pool struct {
	mu      sync.Mutex
	workers int
}

// NewPool builds a pool with n workers.
func NewPool(n int) *Pool {
	return &Pool{workers: n}
}

// Take borrows a worker.
func (p *Pool) Take() int {
	p.mu.Lock()
	defer p.mu.Unlock()
	p.workers--
	return p.workers
}

// Close shuts the pool down.
func (p *Pool) Close() {
	p.mu.Lock()
	defer p.mu.Unlock()
	p.workers = 0
}
