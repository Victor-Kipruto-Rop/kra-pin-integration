//go:build !phase3_http

package main

import (
	"log"
	"net/http"
	"time"
)

func main() {
	c := loadConfig()
	client := &http.Client{Timeout: 20 * time.Second}
	limiter := &Limiter{hits: map[string][]time.Time{}}
	mux := http.NewServeMux()
	mux.HandleFunc("GET /health", func(w http.ResponseWriter, r *http.Request) {
		write(w, 200, map[string]any{"status": "ok", "environment": c.Env, "mock": c.Mock, "services": len(serviceMutates), "writes_enabled": false})
	})
	mux.HandleFunc("POST /v1/kra/", serviceHandler(c, client, limiter))
	srv := &http.Server{Addr: ":" + env("PORT", "8000"), Handler: mux, ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 20 * time.Second, WriteTimeout: 45 * time.Second, IdleTimeout: 60 * time.Second, MaxHeaderBytes: 16 << 10}
	log.Fatal(srv.ListenAndServe())
}
