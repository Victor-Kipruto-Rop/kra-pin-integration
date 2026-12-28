// Command offline-review verifies the local synthetic conformance fixture file.
package main

import (
	"flag"
	"fmt"
	"github.com/Victor-Kipruto-Rop/kra-pin-integration/languages/go/offline_review"
	"io"
	"os"
)

func read(path string) ([]byte, error) {
	f, e := os.Open(path)
	if e != nil {
		return nil, e
	}
	defer f.Close()
	raw, e := io.ReadAll(io.LimitReader(f, offline_review.MaxBytes+1))
	if e != nil || len(raw) > offline_review.MaxBytes {
		return nil, fmt.Errorf("fixture file exceeds limit or cannot be read")
	}
	return raw, nil
}
func run() error {
	registry := flag.String("registry", "", "Path to local contract review registry")
	vectors := flag.String("vectors", "", "Path to local synthetic vectors")
	flag.Parse()
	if *registry == "" || *vectors == "" || flag.NArg() != 0 {
		return fmt.Errorf("local --registry and --vectors required")
	}
	raw, e := read(*registry)
	if e != nil {
		return fmt.Errorf("could not read registry")
	}
	r, e := offline_review.LoadRegistry(raw)
	if e != nil {
		return e
	}
	raw, e = read(*vectors)
	if e != nil {
		return fmt.Errorf("could not read vector file")
	}
	n, e := r.VerifyVectors(raw)
	if e != nil {
		return fmt.Errorf("failed after %d fixture vectors: %w", n, e)
	}
	fmt.Printf("Go offline conformance passed: %d synthetic vectors\n", n)
	return nil
}
func main() {
	if e := run(); e != nil {
		fmt.Fprintln(os.Stderr, e)
		os.Exit(1)
	}
}
