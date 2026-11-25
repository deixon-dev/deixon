package locks

import "sync"

var bare int

type Counter struct {
	mu sync.Mutex
	n  int
}

func UnsafeInc() {
	bare++
}

func (c *Counter) Inc() {
	c.mu.Lock()
	c.n++
	c.mu.Unlock()
}

func (c *Counter) Get() int {
	c.mu.Lock()
	defer c.mu.Unlock()
	return c.n
}

func Run() {
	var c Counter
	go c.Inc()
	c.Inc()
}
