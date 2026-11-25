package sub

var Global = map[string]int{}

func Bump() {
	Global["k"]++
}

func Get() int {
	return Global["k"]
}
