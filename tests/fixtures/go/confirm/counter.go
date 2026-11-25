package confirm

import "sync"

var Total int

func Add() {
	Total++
}

func Bump() {
	Total++
}

func Run() {
	go func() {
		Add()
	}()
	Add()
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

func (c *Counter) addLocked() {
	c.n++
}

func (c *Counter) IncLocked() {
	c.mu.Lock()
	c.addLocked()
	c.mu.Unlock()
}

func (c *Counter) Set(n int) {
	c.n = n
}

func (c *Counter) Close() {
	c.mu.Lock()
	c.n = 0
	c.mu.Unlock()
}

var muA, muB sync.Mutex

func TakeAB() {
	muA.Lock()
	muB.Lock()
	muB.Unlock()
	muA.Unlock()
}

func TakeBA() {
	muB.Lock()
	muA.Lock()
	muA.Unlock()
	muB.Unlock()
}

func RunAB() {
	go TakeAB()
	TakeBA()
}

var wg sync.WaitGroup

func Worker() {
	defer wg.Done()
	Total++
}

func RunWg() {
	wg.Add(1)
	go Worker()
	wg.Wait()
}
