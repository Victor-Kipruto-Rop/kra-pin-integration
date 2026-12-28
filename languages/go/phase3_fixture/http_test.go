package phase3_fixture

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

type httpStore struct {
	fakeStore
	lastDispatch Dispatch
}

func (s *httpStore) Dispatch(ctx context.Context, d Dispatch) (Decision, error) {
	s.lastDispatch = d
	return s.fakeStore.Dispatch(ctx, d)
}

const validHTTPBody = `{"consent":true,"payload":{"subject":"fixture-subject","branch":"fixture-branch","device":"fixture-device","purpose":"fixture-purpose","value":"fixture-value"}}`
const readRoute = "/v1/kra/pin-checker-by-pin"
const writeRoute = "/v1/kra/nil-return-filing"

func httpReq(h http.Handler, route, body, key, idem string) *httptest.ResponseRecorder {
	r := httptest.NewRequest(http.MethodPost, route, strings.NewReader(body))
	if key != "" {
		r.Header.Set("X-API-Key", key)
	}
	if idem != "" {
		r.Header.Set("Idempotency-Key", idem)
	}
	w := httptest.NewRecorder()
	h.ServeHTTP(w, r)
	return w
}
func TestHTTPFixtureGuardAndValidation(t *testing.T) {
	env := map[string]string{"KRA_PHASE3_FIXTURE": "1", "KRA_PHASE3_HTTP": "1", "KRA_PHASE3_HOST": "127.0.0.1", "KRA_PHASE3_PORT": "5432", "KRA_PHASE3_DATABASE": "kra_phase3_fixture", "KRA_PHASE3_USER": "fixture_dispatch_login", "KRA_PHASE3_PASSWORD": "ephemeral", "KRA_PHASE3_HTTP_PORT": "18080", "KRA_PHASE3_EFFECT_PORT": "18081", "KRA_PHASE3_HMAC_KEY": digestA, "KRA_PHASE3_EFFECT_TOKEN": digestB}
	lookup := func(k string) string { return env[k] }
	c, e := HTTPConfigFromEnv(lookup, nil)
	if e != nil || c.Address() != "127.0.0.1:18080" {
		t.Fatal("fixture guard rejected safe config")
	}
	for key, val := range map[string]string{"KRA_PHASE3_HTTP": "true", "KRA_PHASE3_HTTP_PORT": "018080", "KRA_PHASE3_EFFECT_PORT": "18080", "KRA_PHASE3_HMAC_KEY": "short", "KRA_PHASE3_EFFECT_TOKEN": "short", "KRA_PHASE3_HOST": "localhost"} {
		prev := env[key]
		env[key] = val
		if _, e := HTTPConfigFromEnv(lookup, nil); e == nil {
			t.Errorf("invalid configuration %s accepted", key)
		}
		env[key] = prev
	}
	store := &httpStore{fakeStore: fakeStore{decision: Decision{"denied", nil}}}
	h := NewHTTPHandler(c, store)
	key := "fixture-key-" + digestA
	cases := []struct {
		route, body, key, idem string
		status                 int
	}{
		{"/other", validHTTPBody, key, "", 404},
		{readRoute, validHTTPBody, "", "", 401},
		{readRoute, validHTTPBody, digestA, "", 401},
		{readRoute, strings.Replace(validHTTPBody, "\"consent\":true", "\"consent\":false", 1), key, "", 400},
		{readRoute, strings.Replace(validHTTPBody, "\"consent\":true,", "", 1), key, "", 400},
		{readRoute, strings.Replace(validHTTPBody, "\"consent\":true", "\"consent\":null", 1), key, "", 422},
		{readRoute, strings.Replace(validHTTPBody, "\"subject\":", "\"subject\":\"fixture-other\",\"subject\":", 1), key, "", 422},
		{readRoute, strings.Replace(validHTTPBody, "\"subject\":", "\"extra\":\"fixture-other\",\"subject\":", 1), key, "", 422},
		{readRoute, validHTTPBody + " {}", key, "", 422},
		{readRoute, validHTTPBody + strings.Repeat(" ", 8192-len(validHTTPBody)+1), key, "", 422},
		{writeRoute, validHTTPBody, key, "too-short", 400},
		{writeRoute, validHTTPBody, key, "bad ? forbidden idem key", 400},
	}
	for i, c := range cases {
		got := httpReq(h, c.route, c.body, c.key, c.idem)
		if got.Code != c.status || got.Header().Get("Cache-Control") != "no-store" || got.Header().Get("X-Content-Type-Options") != "nosniff" {
			t.Errorf("case %d: status %d", i, got.Code)
		}
		var result ErrorResponse
		if json.Unmarshal(got.Body.Bytes(), &result) != nil || result.Error == "" {
			t.Errorf("case %d: non-generic error", i)
		}
	}
	if store.dispatchCalls != 0 {
		t.Fatal("invalid request reached database")
	}
}
func TestHTTPFixtureDispatchAndFinish(t *testing.T) {
	effects := 0
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		effects++
		var data map[string]string
		if r.Method != "POST" || r.URL.Path != "/effect" || r.Header.Get("Authorization") != "Bearer "+digestB || json.NewDecoder(r.Body).Decode(&data) != nil || len(data) != 1 || (data["kind"] != "read" && data["kind"] != "write") {
			t.Error("unexpected effect input")
		}
		w.WriteHeader(204)
	}))
	defer server.Close()
	c := HTTPConfig{secret: make([]byte, 32), effectPort: strings.TrimPrefix(server.Listener.Addr().String(), "127.0.0.1:"), effectToken: digestB}
	store := &httpStore{fakeStore: fakeStore{decision: Decision{"denied", nil}, finishes: true}}
	h := NewHTTPHandler(c, store)
	key := "fixture-key-" + digestA
	idem := "fixture-idempotency-001"
	for _, state := range []string{"unauthenticated", "denied", "rate-limited", "invalid-idempotency", "pending", "unknown", "reconciled-applied", "reconciled-not-applied", "completed", "conflict"} {
		tenant := ptr(digestA)
		if state == "unauthenticated" || state == "denied" || state == "rate-limited" || state == "invalid-idempotency" {
			tenant = nil
		}
		store.decision = Decision{state, tenant}
		w := httpReq(h, writeRoute, validHTTPBody, key, idem)
		if state == "rate-limited" && (w.Code != 429 || w.Header().Get("Retry-After") != "60") {
			t.Error("rate-limit metadata missing")
		}
	}
	if effects != 0 || store.finishCalls != 0 {
		t.Fatal("effect reached denied or prior state")
	}
	store.decision = Decision{"authorized", ptr(digestA)}
	if w := httpReq(h, readRoute, validHTTPBody, key, ""); w.Code != 200 || effects != 1 || store.lastDispatch.IdemKey != nil {
		t.Fatal("authorized read failed")
	}
	store.decision = Decision{"reserved", ptr(digestA)}
	if w := httpReq(h, writeRoute, validHTTPBody, key, idem); w.Code != 200 || effects != 2 || store.lastFinish.State != "completed" || store.lastFinish.Ticket != *store.lastDispatch.Ticket {
		t.Fatal("reserved mutation did not finish")
	}
	ticket := *store.lastDispatch.Ticket
	if w := httpReq(h, writeRoute, strings.Replace(validHTTPBody, "fixture-value", "fixture-uncertain", 1), key, idem); w.Code != 502 || effects != 3 || store.lastFinish.State != "unknown" || ticket == *store.lastDispatch.Ticket {
		t.Fatal("uncertainty not finalized or ticket reused")
	}
	store.finishes = false
	if w := httpReq(h, writeRoute, validHTTPBody, key, idem); w.Code != 503 || effects != 4 {
		t.Fatal("failed finalization did not fail closed")
	}
}
