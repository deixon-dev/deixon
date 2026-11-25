package sub

var Label = "a"
var Current = 0

func Tag() string {
	Current++
	return Label
}
