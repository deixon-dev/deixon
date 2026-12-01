package inittrack

// R3 ground truth: a compared-and-stored cache fires; a compare that never stores does not.
type Cache struct {
	values [4]int
	counts [4]int
	target int
}

func NewCache() *Cache {
	return &Cache{values: [4]int{}, counts: [4]int{}, target: -1}
}

func (c *Cache) Cachem(fresh [4]int) {
	if c.values == fresh {
		return
	}
	c.values = fresh
}

func (c *Cache) Peek(f [4]int) bool {
	return c.values == f
}

// `counts` is compared only through the loop alias `v`: fires via the alias.
func (c *Cache) Resync(fresh [4]int) {
	for _, v := range c.counts {
		if v == len(fresh) {
			c.counts = fresh
		}
	}
}

func (c *Cache) Get() [4]int {
	return c.values
}
