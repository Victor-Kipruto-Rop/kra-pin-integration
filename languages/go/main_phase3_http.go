//go:build phase3_http

package main

import (
	"net/http"
	"os"
	"time"

	fixture "github.com/Victor-Kipruto-Rop/kra-pin-integration/languages/go/phase3_fixture"
)

func main() {
	c, err := fixture.HTTPConfigFromEnv(os.Getenv, os.Environ())
	if err != nil {
		os.Exit(1)
	}
	adapter, err := fixture.Open(c.DB)
	if err != nil {
		os.Exit(1)
	}
	defer adapter.Close()
	protocol := fixture.NewHTTPHandler(c, adapter)
	// The actual service router is reused; this injection exists in the
	// explicitly tagged fixture executable only. Never listen on all interfaces.
	handler := serviceHandler(Config{}, nil, nil, protocol)
	server := &http.Server{Addr: c.Address(), Handler: handler, ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 10 * time.Second, WriteTimeout: 40 * time.Second, IdleTimeout: 15 * time.Second, MaxHeaderBytes: 16 << 10}
	if server.ListenAndServe() != nil {
		os.Exit(1)
	}
}
