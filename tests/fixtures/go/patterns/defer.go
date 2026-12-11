package patterns

// A deferred close runs at the function's return, after every send written in the body: a send below a
// `defer close(ch)` reaches an open channel, so nothing here can send on a closed one.
func DeferredCloseFallback(peers []string) chan error {
	fallbackCh := make(chan error, 1)
	defer close(fallbackCh)
	for _, p := range peers {
		fallbackCh <- dial(p)
		break
	}
	return fallbackCh
}

// Two closes on one channel, one of them deferred: both run, and the second panics. A deferred close is
// still a close for the count of them.
func DeferredAndImmediateClose(ch chan int) {
	close(ch)
	defer close(ch)
}

// A literal handed to a deferred call: the call is deferred, but the statements in the body run at their own
// lines when it is made, so the close inside it is still a close before the send that follows it.
func DeferredArgClosure(ch chan int) {
	defer after(func() {
		close(ch)
		ch <- 1
	})
}

func after(f func()) {
	f()
}

func dial(peer string) error {
	return nil
}
