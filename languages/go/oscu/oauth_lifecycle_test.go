package oscu

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"os"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
)

// Tests run the actual synthetic-only SDK and never make a network request.
func tokenJSON(token string, ttl any) string {
	data, _ := json.Marshal(map[string]any{"access_token": token, "expires_in": ttl})
	return string(data)
}
func TestOAuthTokenCacheAndShortLifetimeRefresh(t *testing.T) {
	for _, expires := range []any{3600, "3600", 86400, "86400", 60, "60", 1, "1"} {
		t.Run(fmt.Sprintf("%T-%v", expires, expires), func(t *testing.T) {
			tokens, operations := 0, 0
			var used []string
			client, e := NewClient("fixture-key", "fixture-secret", "fixture-app", &http.Client{Transport: SyntheticTransport(func(r *http.Request) (*http.Response, error) {
				if r.URL.String() == tokenURL {
					tokens++
					return syntheticResponse(r, 200, tokenJSON(fmt.Sprintf("fixture-token-%d", tokens), expires)), nil
				}
				operations++
				used = append(used, r.Header.Get("Authorization"))
				return syntheticResponse(r, 200, `{"mock":true}`), nil
			})})
			if e != nil {
				t.Fatal(e)
			}
			for i := 0; i < 2; i++ {
				if _, e = client.Invoke(context.Background(), "branch-list", map[string]any{}, fixtureContext(), false); e != nil {
					t.Fatal(e)
				}
			}
			wanted := 1
			if fmt.Sprint(expires) == "60" || fmt.Sprint(expires) == "1" {
				wanted = 2
			}
			if tokens != wanted || operations != 2 || used[0] != "Bearer fixture-token-1" || used[1] != fmt.Sprintf("Bearer fixture-token-%d", wanted) {
				t.Fatal("unexpected token cache/refresh behavior")
			}
		})
	}
}
func TestOAuthUnauthorizedInvalidatesWithoutRetry(t *testing.T) {
	for _, mutation := range []bool{false, true} {
		t.Run(fmt.Sprint(mutation), func(t *testing.T) {
			tokens, operations := 0, 0
			client, e := NewClient("fixture-key", "fixture-secret", "fixture-app", &http.Client{Transport: SyntheticTransport(func(r *http.Request) (*http.Response, error) {
				if r.URL.String() == tokenURL {
					tokens++
					return syntheticResponse(r, 200, tokenJSON(fmt.Sprintf("fixture-token-%d", tokens), 3600)), nil
				}
				operations++
				if operations == 1 {
					if r.Header.Get("Authorization") != "Bearer fixture-token-1" {
						t.Error("first operation unexpected token")
					}
					return syntheticResponse(r, 401, `{}`), nil
				}
				if r.Header.Get("Authorization") != "Bearer fixture-token-2" {
					t.Error("401 token was reused")
				}
				return syntheticResponse(r, 200, `{"mock":true}`), nil
			})})
			if e != nil {
				t.Fatal(e)
			}
			op := "branch-list"
			if mutation {
				op = "save-item"
			}
			_, e = client.Invoke(context.Background(), op, map[string]any{}, fixtureContext(), mutation)
			var apiError *OscuError
			if !errors.As(e, &apiError) || apiError.OutcomeUnknown != mutation || tokens != 1 || operations != 1 {
				t.Fatal("unauthorized operation was retried or misclassified")
			}
			if mutation && apiError.Code != "oscu_outcome_unknown" {
				t.Fatal("unauthorized mutation not uncertain")
			}
			// Next independent read may refresh; never replay the failed mutation.
			if _, e = client.Invoke(context.Background(), "branch-list", map[string]any{}, fixtureContext(), false); e != nil || tokens != 2 || operations != 2 {
				t.Fatal("next read did not refresh invalidated token")
			}
		})
	}
}
func TestOAuthMalformedTokenNeverDispatches(t *testing.T) {
	cases := []struct {
		name      string
		status    int
		body      string
		transport bool
	}{
		{"endpoint-network-error", 0, "", true},
		{"endpoint-401", 401, `{}`, false},
		{"endpoint-429", 429, `{}`, false},
		{"endpoint-503", 503, `{}`, false},
		{"endpoint-redirect", 307, `{}`, false},
		{"empty", 200, "", false},
		{"invalid-json", 200, "not-json", false},
		{"trailing", 200, `{"access_token":"fixture","expires_in":3600}{}`, false},
		{"not-object", 200, `[]`, false},
		{"missing-token", 200, `{"expires_in":3600}`, false},
		{"missing-expiry", 200, `{"access_token":"fixture"}`, false},
		{"empty-token", 200, tokenJSON("", 3600), false},
		{"non-string-token", 200, `{"access_token":1,"expires_in":3600}`, false},
		{"space-token", 200, tokenJSON("fixture token", 3600), false},
		{"crlf-token", 200, tokenJSON("fixture\r\n", 3600), false},
		{"non-ascii-token", 200, tokenJSON("fixture-é", 3600), false},
		{"invalid-bearer-token", 200, tokenJSON("fixture%token", 3600), false},
		{"oversized-token", 200, tokenJSON(strings.Repeat("a", maxTokenBytes+1), 3600), false},
		{"oversized-response", 200, strings.Repeat("x", maxTokenResponseBytes+1), false},
		{"bad-utf8", 200, string([]byte{0xff}), false},
		{"duplicate-token", 200, `{"access_token":"fixture","access_token":"fixture-other","expires_in":3600}`, false},
		{"duplicate-escaped-expiry", 200, `{"access_token":"fixture","expires_in":3600,"expires_\u0069n":60}`, false},
		{"zero-ttl", 200, tokenJSON("fixture", 0), false},
		{"negative-ttl", 200, tokenJSON("fixture", -1), false},
		{"high-ttl", 200, tokenJSON("fixture", 86401), false},
		{"null-ttl", 200, tokenJSON("fixture", nil), false},
		{"bool-ttl", 200, tokenJSON("fixture", true), false},
		{"fractional-ttl", 200, tokenJSON("fixture", 1.5), false},
		{"float-ttl", 200, `{"access_token":"fixture","expires_in":60.0}`, false},
		{"exponent-ttl", 200, `{"access_token":"fixture","expires_in":1e3}`, false},
		{"zero-string-ttl", 200, tokenJSON("fixture", "0"), false},
		{"negative-string-ttl", 200, tokenJSON("fixture", "-1"), false},
		{"plus-string-ttl", 200, tokenJSON("fixture", "+60"), false},
		{"leading-zero-string-ttl", 200, tokenJSON("fixture", "060"), false},
		{"space-string-ttl", 200, tokenJSON("fixture", " 60"), false},
		{"high-string-ttl", 200, tokenJSON("fixture", "86401"), false},
		{"decimal-string-ttl", 200, tokenJSON("fixture", "60.0"), false},
		{"unicode-string-ttl", 200, tokenJSON("fixture", "６０"), false},
		{"empty-string-ttl", 200, tokenJSON("fixture", ""), false},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			tokens, operations := 0, 0
			client, e := NewClient("fixture-key", "fixture-secret", "fixture-app", &http.Client{Transport: SyntheticTransport(func(r *http.Request) (*http.Response, error) {
				if r.URL.String() != tokenURL {
					operations++
					return syntheticResponse(r, 200, `{}`), nil
				}
				tokens++
				if tc.transport {
					return nil, errors.New("fixture failure")
				}
				res := syntheticResponse(r, tc.status, tc.body)
				if tc.status == 307 {
					res.Header.Set("Location", "https://fixture.invalid/never-follow")
				}
				return res, nil
			})})
			if e != nil {
				t.Fatal(e)
			}
			out, e := client.Invoke(context.Background(), "save-item", map[string]any{}, fixtureContext(), true)
			var apiErr *OscuError
			if len(out) != 0 || !errors.As(e, &apiErr) || apiErr.Code != "oscu_auth_failed" || apiErr.OutcomeUnknown || tokens != 1 || operations != 0 {
				t.Fatal("invalid token authorized an operation or was misclassified")
			}
		})
	}
}
func TestOAuthBoundedTokenAndConcurrentSingleFlight(t *testing.T) {
	token := strings.Repeat("a", maxTokenBytes-6) + "._~+/="
	var tokens, ops atomic.Int32
	client, e := NewClient("fixture-key", "fixture-secret", "fixture-app", &http.Client{Transport: SyntheticTransport(func(r *http.Request) (*http.Response, error) {
		if r.URL.String() == tokenURL {
			tokens.Add(1)
			return syntheticResponse(r, 200, tokenJSON(token, "86400")), nil
		}
		ops.Add(1)
		if r.Header.Get("Authorization") != "Bearer "+token {
			return nil, errors.New("wrong token")
		}
		return syntheticResponse(r, 200, `{"mock":true}`), nil
	})})
	if e != nil {
		t.Fatal(e)
	}
	var wg sync.WaitGroup
	start := make(chan struct{})
	for i := 0; i < 16; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			<-start
			if _, e := client.Invoke(context.Background(), "branch-list", map[string]any{}, fixtureContext(), false); e != nil {
				t.Error(e)
			}
		}()
	}
	close(start)
	wg.Wait()
	if tokens.Load() != 1 || ops.Load() != 16 {
		t.Fatal("concurrent valid-token requests not single-flight")
	}
}

// While a stale request is in flight, a second request can invalidate and
// refresh the cache. The first request's delayed 401 must not invalidate the
// replacement generation, even if the issuer happens to return the same text.
func TestOAuthLateUnauthorizedDoesNotEraseRefreshedGeneration(t *testing.T) {
	var tokens, ops atomic.Int32
	started, release := make(chan struct{}), make(chan struct{})
	client, e := NewClient("fixture-key", "fixture-secret", "fixture-app", &http.Client{Transport: SyntheticTransport(func(r *http.Request) (*http.Response, error) {
		if r.URL.String() == tokenURL {
			tokens.Add(1)
			return syntheticResponse(r, 200, tokenJSON("fixture-identical-token", 3600)), nil
		}
		n := ops.Add(1)
		if n == 1 {
			close(started)
			<-release
			return syntheticResponse(r, 401, `{}`), nil
		}
		if n == 2 {
			return syntheticResponse(r, 401, `{}`), nil
		}
		return syntheticResponse(r, 200, `{"mock":true}`), nil
	})})
	if e != nil {
		t.Fatal(e)
	}
	invoke := func() error {
		_, e := client.Invoke(context.Background(), "branch-list", map[string]any{}, fixtureContext(), false)
		return e
	}
	done := make(chan error, 1)
	go func() { done <- invoke() }()
	<-started
	if e := invoke(); e == nil {
		close(release)
		<-done
		t.Fatal("second request should invalidate token")
	}
	if e := invoke(); e != nil {
		close(release)
		<-done
		t.Fatal("third request should refresh")
	}
	close(release)
	if e := <-done; e == nil {
		t.Fatal("late 401 should be rejected")
	}
	if e := invoke(); e != nil || tokens.Load() != 2 || ops.Load() != 4 {
		t.Fatal("late 401 invalidated replacement token")
	}
}

func TestOAuthSharedTokenVectors(t *testing.T) {
	raw, e := os.ReadFile("../../../contracts/fixtures/phase5-oscu-token-vectors.json")
	if e != nil {
		t.Fatal(e)
	}
	var fixture struct {
		Scope string `json:"scope"`
		Cases []struct {
			ID       string `json:"id"`
			Status   int    `json:"http_status"`
			Body     string `json:"body"`
			Accepted bool   `json:"accepted"`
		} `json:"cases"`
	}
	if e = json.Unmarshal(raw, &fixture); e != nil || fixture.Scope != "synthetic-token-fixture-only" || len(fixture.Cases) != 57 {
		t.Fatal("invalid shared fixture")
	}
	seen := map[string]bool{}
	accepted := 0
	for _, v := range fixture.Cases {
		if v.ID == "" || seen[v.ID] {
			t.Fatal("duplicate or empty vector ID")
		}
		seen[v.ID] = true
		if v.Accepted {
			accepted++
		}
		t.Run(v.ID, func(t *testing.T) {
			tokenCalls, opCalls := 0, 0
			client, e := NewClient("fixture-key", "fixture-secret", "fixture-app", &http.Client{Transport: SyntheticTransport(func(r *http.Request) (*http.Response, error) {
				if r.URL.String() == tokenURL {
					tokenCalls++
					return syntheticResponse(r, v.Status, v.Body), nil
				}
				opCalls++
				var metadata struct {
					Token string `json:"access_token"`
				}
				if !v.Accepted || json.Unmarshal([]byte(v.Body), &metadata) != nil || r.Header.Get("Authorization") != "Bearer "+metadata.Token {
					t.Error("unexpected operation dispatch/token")
				}
				return syntheticResponse(r, 200, `{"mock":true}`), nil
			})})
			if e != nil {
				t.Fatal(e)
			}
			out, e := client.Invoke(context.Background(), "save-item", map[string]any{}, fixtureContext(), true)
			if v.Accepted {
				if e != nil || string(out) != `{"mock":true}` || tokenCalls != 1 || opCalls != 1 {
					t.Fatal("accepted vector rejected")
				}
			} else {
				var apiErr *OscuError
				if len(out) != 0 || !errors.As(e, &apiErr) || apiErr.Code != "oscu_auth_failed" || apiErr.OutcomeUnknown || tokenCalls != 1 || opCalls != 0 {
					t.Fatal("rejected vector dispatched or misclassified")
				}
			}
		})
	}
	if accepted != 9 {
		t.Fatalf("expected nine accepted vectors, got %d", accepted)
	}
}
func TestOAuthTokenMetadataRecursiveDuplicatesAndResponseBoundary(t *testing.T) {
	good := `{"access_token":"fixture-token","expires_in":3600,"extra":[{"nested":{"a":1}},{"a":2}]}`
	exact := good + strings.Repeat(" ", maxTokenResponseBytes-len(good))
	cases := []struct {
		name, body string
		valid      bool
	}{
		{"exact-16KiB", exact, true},
		{"16KiB-plus-one", exact + " ", false},
		{"nested-object-duplicate", `{"access_token":"fixture-token","expires_in":3600,"extra":[{"nested":{"a":1,"\u0061":2}}]}`, false},
		{"unknown-unescaped-nested-number", `{"access_token":"fixture-token","expires_in":3600,"extra":{"number":1e999}}`, true},
		{"unicode-whitespace-outside", good + "\u00a0", false},
		{"unicode-whitespace-token", tokenJSON("fixture\u2003token", 3600), false},
		{"unicode-whitespace-ttl", tokenJSON("fixture-token", "3600\u2003"), false},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			ops := 0
			client, e := NewClient("fixture-key", "fixture-secret", "fixture-app", &http.Client{Transport: SyntheticTransport(func(r *http.Request) (*http.Response, error) {
				if r.URL.String() == tokenURL {
					return syntheticResponse(r, 200, tc.body), nil
				}
				ops++
				return syntheticResponse(r, 200, `{}`), nil
			})})
			if e != nil {
				t.Fatal(e)
			}
			_, e = client.Invoke(context.Background(), "branch-list", map[string]any{}, fixtureContext(), false)
			if tc.valid != (e == nil) || tc.valid != (ops == 1) {
				t.Fatal("unexpected metadata validation")
			}
		})
	}
}
