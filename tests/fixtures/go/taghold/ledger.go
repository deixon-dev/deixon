// Package taghold is a fixture: a mutex kept in a struct field, taken in one
// order by one method and the other order by another. Nothing here is run by
// the tests; the extractor reads it and the confirmation is static.
package taghold

import "sync"

// Ledger keeps two mirrors of one tally, each behind its own mutex field.
type Ledger struct {
	guard  sync.Mutex
	mirror sync.Mutex
	total  int
	copy   int
}

// Deposit takes the guard first.
func (l *Ledger) Deposit() {
	l.guard.Lock()
	l.mirror.Lock()
	l.copy = l.total
	l.mirror.Unlock()
	l.guard.Unlock()
}

// Withdraw takes the mirror first.
func (l *Ledger) Withdraw() {
	l.mirror.Lock()
	l.guard.Lock()
	l.total = l.copy
	l.guard.Unlock()
	l.mirror.Unlock()
}

// gate is a mutex held in a package variable.
var gate sync.Mutex

// Pass holds the package mutex for the length of one call.
func Pass() {
	gate.Lock()
	shared.total = shared.copy
	gate.Unlock()
}

// shared is the one Ledger both entry points work on.
var shared Ledger

// Run starts the two orders from one goroutine each.
func Run() {
	go shared.Deposit()
	shared.Withdraw()
}
