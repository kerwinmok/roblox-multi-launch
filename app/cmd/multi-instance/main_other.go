//go:build !windows

package main

import (
	"fmt"
	"os"
)

func main() {
	fmt.Fprintln(os.Stderr, "Roblox Multi-Instance is a Windows 10/11 desktop app.")
	os.Exit(1)
}
