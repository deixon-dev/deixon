package a

var Cache = map[string]int{}

func Put(k string) {
	Cache[k]++
}
