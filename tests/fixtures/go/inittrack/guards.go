package inittrack

// R2 ground truth: one open division fires; guarded, &&-guarded and set-first do not.
type Guards struct {
	rate int
	size int
	band int
}

func NewGuards() *Guards {
	return &Guards{rate: 0, size: 0, band: 0}
}

func (g *Guards) Load(r int) {
	g.rate = r
	g.size = r
	g.band = r
}

func (g *Guards) Speed() int {
	return 100 / g.rate
}

func (g *Guards) Guarded() int {
	if g.rate != 0 {
		return 100 / g.rate
	}
	return 0
}

func (g *Guards) AndGuarded() int {
	if g.size > 0 && 100/g.size > 1 {
		return 1
	}
	return 0
}

func (g *Guards) SetFirst() int {
	g.band = 5
	return 100 / g.band
}
