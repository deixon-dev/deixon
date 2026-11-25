package multimod

import "example.com/multimod/sub"

func Hit() {
	sub.Global["k"]++
}

func Run() {
	go sub.Bump()
	Hit()
}
