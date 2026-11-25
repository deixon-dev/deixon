package races

var count int
var seen = map[string]int{}

// Bump is safe for concurrent use.
func Bump() {
	count++
}

// Remember must not be called concurrently.
func Remember(k string) {
	seen[k]++
}

func Run() {
	go Bump()
	Bump()
	go Remember("a")
	Remember("b")
}
