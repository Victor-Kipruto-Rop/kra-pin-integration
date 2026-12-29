package phase3_fixture

import (
	"bytes"
	"context"
	"crypto/hmac"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"io"
	"net"
	"net/http"
	"regexp"
	"strconv"
	"strings"
	"time"
)

var fixtureKey = regexp.MustCompile("^fixture-key-[0-9a-f]{64}$")
var fixtureValue = regexp.MustCompile("^fixture-[a-z0-9-]{1,64}$")
var fixtureIdem = regexp.MustCompile("^[A-Za-z0-9._:-]{16,128}$")

type HTTPConfig struct {
	DB                            Config
	port, effectPort, effectToken string
	secret                        []byte
}

func canonicalPort(s string) bool {
	n, e := strconv.Atoi(s)
	return e == nil && n > 0 && n <= 65535 && strconv.Itoa(n) == s
}
func HTTPConfigFromEnv(lookup func(string) string, environ []string) (HTTPConfig, error) {
	db, e := ConfigFromEnv(lookup, environ)
	port, effectPort := lookup("KRA_PHASE3_HTTP_PORT"), lookup("KRA_PHASE3_EFFECT_PORT")
	key, token := lookup("KRA_PHASE3_HMAC_KEY"), lookup("KRA_PHASE3_EFFECT_TOKEN")
	if e != nil || lookup("KRA_PHASE3_HTTP") != "1" || !canonicalPort(port) || !canonicalPort(effectPort) || !validDigest(key) || !validDigest(token) || port == effectPort || port == db.port || effectPort == db.port {
		return HTTPConfig{}, ErrInvalid
	}
	secret, _ := hex.DecodeString(key)
	return HTTPConfig{db, port, effectPort, token, secret}, nil
}
func (c HTTPConfig) Address() string { return net.JoinHostPort("127.0.0.1", c.port) }

type HTTPHandler struct {
	config HTTPConfig
	store  fixtureStore
	client *http.Client
}

func NewHTTPHandler(c HTTPConfig, store fixtureStore) *HTTPHandler {
	return &HTTPHandler{c, store, &http.Client{Timeout: 3 * time.Second, Transport: &http.Transport{Proxy: nil, DialContext: (&net.Dialer{Timeout: 2 * time.Second}).DialContext, DisableKeepAlives: true}, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}}
}
func (h *HTTPHandler) hash(domain string, parts ...string) string {
	mac := hmac.New(sha256.New, h.config.secret)
	_, _ = mac.Write([]byte(strings.Join(append([]string{"kra-http-fixture-v1", domain}, parts...), "\x00")))
	return hex.EncodeToString(mac.Sum(nil))
}
func send(w http.ResponseWriter, status int, data any) {
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("X-Content-Type-Options", "nosniff")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(data)
}
func fail(w http.ResponseWriter, status int, code string) { send(w, status, ErrorResponse{code}) }
func ok(w http.ResponseWriter, status string) {
	send(w, 200, map[string]any{"status": status, "mock": true})
}
func (h *HTTPHandler) effect(ctx context.Context, kind string) bool {
	data, _ := json.Marshal(map[string]string{"kind": kind})
	req, e := http.NewRequestWithContext(ctx, http.MethodPost, "http://"+net.JoinHostPort("127.0.0.1", h.config.effectPort)+"/effect", bytes.NewReader(data))
	if e != nil {
		return false
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Authorization", "Bearer "+h.config.effectToken)
	// No implicit retries, proxies, or redirects; prevent request replay.
	req.GetBody = nil
	response, e := h.client.Do(req)
	if e != nil {
		return false
	}
	defer response.Body.Close()
	return response.StatusCode == 204
}
func (h *HTTPHandler) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	mutates := false
	var operation string
	switch {
	case r.Method == http.MethodPost && r.URL.Path == "/v1/kra/pin-checker-by-pin":
		operation = "kra:pin-checker-by-pin"
	case r.Method == http.MethodPost && r.URL.Path == "/v1/kra/nil-return-filing":
		operation = "kra:nil-return-filing"
		mutates = true
	default:
		fail(w, 404, "not_found")
		return
	}
	keys := r.Header.Values("X-API-Key")
	if len(keys) != 1 || !fixtureKey.MatchString(keys[0]) {
		fail(w, 401, "unauthenticated")
		return
	}
	body, e := io.ReadAll(http.MaxBytesReader(w, r.Body, MaxLineBytes))
	if e != nil {
		fail(w, 422, "invalid")
		return
	}
	m, e := decodeObject(body)
	if e != nil {
		fail(w, 422, "invalid")
		return
	}
	// Missing and false consent differ from malformed types or unknown fields.
	for k := range m {
		if k != "consent" && k != "payload" {
			fail(w, 422, "invalid")
			return
		}
	}
	consent, exists := m["consent"]
	if !exists || bytes.Equal(consent, []byte("false")) {
		fail(w, 400, "invalid")
		return
	}
	if !bytes.Equal(consent, []byte("true")) || !exact(m, "consent", "payload") {
		fail(w, 422, "invalid")
		return
	}
	p, e := decodeObject(m["payload"])
	if e != nil || !exact(p, "subject", "branch", "device", "purpose", "value") {
		fail(w, 422, "invalid")
		return
	}
	values := map[string]string{}
	for _, k := range []string{"subject", "branch", "device", "purpose", "value"} {
		v, e := field(p, k)
		if e != nil || !fixtureValue.MatchString(v) {
			fail(w, 422, "invalid")
			return
		}
		values[k] = v
	}
	d := Dispatch{Credential: h.hash("credential", keys[0]), Operation: operation, Context: h.hash("context", values["subject"], values["branch"], values["device"]), Purpose: h.hash("purpose", values["purpose"])}
	if mutates {
		idem := r.Header.Values("Idempotency-Key")
		if len(idem) != 1 || !fixtureIdem.MatchString(idem[0]) {
			fail(w, 400, "invalid")
			return
		}
		id, fingerprint := h.hash("idem", idem[0]), h.hash("fingerprint", values["subject"], values["branch"], values["device"], values["purpose"], values["value"])
		var random [32]byte
		if _, e = rand.Read(random[:]); e != nil {
			fail(w, 503, "unavailable")
			return
		}
		ticket := h.hash("ticket", hex.EncodeToString(random[:]))
		d.IdemKey, d.Fingerprint, d.Ticket = &id, &fingerprint, &ticket
	}
	decision, e := h.store.Dispatch(r.Context(), d)
	if e != nil || !decision.valid() {
		fail(w, 503, "unavailable")
		return
	}
	switch decision.Decision {
	case "denied":
		fail(w, 403, "denied")
	case "unauthenticated":
		fail(w, 401, "unauthenticated")
	case "rate-limited":
		w.Header().Set("Retry-After", "60")
		fail(w, 429, "rate_limited")
	case "conflict":
		fail(w, 409, "conflict")
	case "pending", "unknown", "reconciled-not-applied":
		fail(w, 409, "outcome_unresolved")
	case "invalid-idempotency":
		fail(w, 400, "invalid")
	case "completed", "reconciled-applied":
		if !mutates {
			fail(w, 503, "unavailable")
			return
		}
		ok(w, "fixture_replayed")
	case "authorized":
		if mutates {
			fail(w, 503, "unavailable")
			return
		}
		if !h.effect(r.Context(), "read") {
			fail(w, 502, "outcome_unknown")
			return
		}
		ok(w, "fixture_read")
	case "reserved":
		if !mutates {
			fail(w, 503, "unavailable")
			return
		}
		confirmed := h.effect(r.Context(), "write") && values["value"] != "fixture-uncertain"
		state := "unknown"
		if confirmed {
			state = "completed"
		}
		// A disconnect must not prevent durable finalization; use independent,
		// bounded DB timeout provided by the adapter.
		finished, e := h.store.Finish(context.WithoutCancel(r.Context()), Finish{*decision.Tenant, d.Operation, *d.IdemKey, *d.Ticket, state})
		if e != nil || !finished.Finished {
			fail(w, 503, "unavailable")
			return
		}
		if !confirmed {
			fail(w, 502, "outcome_unknown")
			return
		}
		ok(w, "fixture_completed")
	}
}
