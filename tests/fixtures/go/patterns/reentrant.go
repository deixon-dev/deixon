package patterns

// GoodPool's Reset refuses while a lifetime is active (the refuse half of the reentrant contract).
type GoodPool struct {
	active bool
	cursor int
}

func (p *GoodPool) Reset() {
	if p.active {
		return
	}
	p.active = true
	p.cursor = 0
}

// BadPool's Reset resets the cursor with no re-entry guard.
type BadPool struct {
	cursor int
}

func (p *BadPool) Reset() {
	p.cursor = 0
}
