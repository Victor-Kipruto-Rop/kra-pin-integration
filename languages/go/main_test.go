package main

import (
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

func TestCatalogContainsAll22Services(t *testing.T) {
	if got := len(serviceMutates); got != 22 {
		t.Fatalf("expected 22 services, got %d", got)
	}
	for _, id := range []string{"authorization", "pin-checker-by-pin", "pin-checker-by-id", "fetch-taxpayer-obligations", "know-kra-tax-service-office", "tax-compliance-certificate-application", "tax-compliance-certificate-checker", "vat-exemption-checker", "it-exemption-checker", "nil-return-filing", "tot-return-filing", "income-tax-withholding-prn-generation", "vat-withholding-prn-generation", "rental-withholding-prn-generation", "excise-license-checker-by-pin", "excise-license-checker-by-certificate-number", "customs-declaration-status-checker", "customs-tax-calculator", "import-certificate-checker-by-pin", "import-certificate-checker-by-cert-number", "invoice-checker", "etims-oscu-integrator-automated-testing"} {
		if _, ok := serviceMutates[id]; !ok {
			t.Errorf("missing service %s", id)
		}
	}
}

func TestUnmappedServiceDoesNotInventEndpoint(t *testing.T) {
	c := Config{Env: "sandbox", Base: "https://sbx.kra.go.ke", Paths: map[string]string{}}
	status, _, err := invoke(c, &http.Client{}, "nil-return-filing", map[string]any{"taxPeriod": "2026"})
	if err != nil {
		t.Fatal(err)
	}
	if status != 501 {
		t.Fatalf("expected 501 for unconfigured upstream mapping, got %d", status)
	}
}

func TestUnknownServiceIsNotCatalogued(t *testing.T) {
	if _, ok := serviceMutates["invented-service"]; ok {
		t.Fatal("unexpected service")
	}
}

func TestCatalogHandlerRequiresConsentAndIdempotency(t *testing.T) {
	c := Config{Env: "sandbox", Base: "https://sbx.kra.go.ke", Mock: true, APIKeys: []string{"ci-test-key"}}
	limiter := &Limiter{hits: map[string][]time.Time{}}
	handler := serviceHandler(c, &http.Client{}, limiter)
	request := func(path, body, idem string) *httptest.ResponseRecorder {
		req := httptest.NewRequest(http.MethodPost, "/v1/kra/"+path, strings.NewReader(body))
		req.Header.Set("X-API-Key", "ci-test-key")
		if idem != "" {
			req.Header.Set("Idempotency-Key", idem)
		}
		rec := httptest.NewRecorder()
		handler(rec, req)
		return rec
	}
	if got := request("pin-checker-by-pin", `{"consent":false,"payload":{}}`, "").Code; got != 400 {
		t.Fatalf("consent status=%d", got)
	}
	if got := request("nil-return-filing", `{"consent":true,"payload":{}}`, "").Code; got != 400 {
		t.Fatalf("idempotency status=%d", got)
	}
	if got := request("pin-checker-by-pin", `{"consent":true,"payload":{}}`, "").Code; got != 501 {
		t.Fatalf("mock fail-closed status=%d", got)
	}
}

type roundTripFunc func(*http.Request) (*http.Response, error)

func (fn roundTripFunc) RoundTrip(req *http.Request) (*http.Response, error) { return fn(req) }
func TestMappedReadFailsClosedWithoutVerifiedContract(t *testing.T) {
	var calls atomic.Int32
	client := &http.Client{Transport: roundTripFunc(func(req *http.Request) (*http.Response, error) {
		calls.Add(1)
		t.Error("unverified mapped read must not contact KRA")
		return nil, nil
	})}
	c := Config{Env: "sandbox", Base: "https://sbx.kra.go.ke", Key: "test-consumer", Secret: "test-secret", Paths: map[string]string{"pin-checker-by-pin": "/checker"}, Methods: map[string]string{"pin-checker-by-pin": "GET"}}
	status, _, err := invoke(c, client, "pin-checker-by-pin", map[string]any{"KRAPIN": "synthetic"})
	if err != nil {
		t.Fatal(err)
	}
	if status != 501 || calls.Load() != 0 {
		t.Fatalf("expected blocked request; status=%d calls=%d", status, calls.Load())
	}
}

func TestAuthorizationDoesNotExposeToken(t *testing.T) {
	c := Config{Env: "sandbox", Base: "https://sbx.kra.go.ke", Key: "synthetic-auth-only", Secret: "synthetic-secret"}
	client := &http.Client{Transport: roundTripFunc(func(req *http.Request) (*http.Response, error) {
		if req.Method != "GET" || req.URL.Path != "/v1/token/generate" {
			t.Error("unexpected token call")
		}
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(`{"access_token":"synthetic-token","expires_in":3600}`)), Header: make(http.Header), Request: req}, nil
	})}
	status, data, err := invoke(c, client, "authorization", map[string]any{})
	if err != nil || status != 200 {
		t.Fatalf("status %d error %v", status, err)
	}
	result, ok := data.(map[string]any)
	if !ok || len(result) != 2 || result["authorized"] != true || result["token_type"] != "Bearer" {
		t.Fatalf("unexpected metadata %#v", data)
	}
}

func TestConcurrentWritesFailClosed(t *testing.T) {
	key := strings.Repeat("x", 32)
	c := Config{Env: "sandbox", Base: "https://sbx.kra.go.ke", APIKeys: []string{key}, Scopes: map[string][]string{callerID(key): {"nil-return-filing"}}, Paths: map[string]string{"nil-return-filing": "/synthetic"}, Methods: map[string]string{"nil-return-filing": "POST"}}
	var calls atomic.Int32
	client := &http.Client{Transport: roundTripFunc(func(req *http.Request) (*http.Response, error) {
		calls.Add(1)
		t.Error("mutating request must not leave proxy")
		return nil, nil
	})}
	h := serviceHandler(c, client, &Limiter{hits: map[string][]time.Time{}})
	var wg sync.WaitGroup
	for i := 0; i < 8; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			req := httptest.NewRequest(http.MethodPost, "/v1/kra/nil-return-filing", strings.NewReader(`{"consent":true,"payload":{"test":true}}`))
			req.Header.Set("X-API-Key", key)
			req.Header.Set("Idempotency-Key", "synthetic-request-key")
			rec := httptest.NewRecorder()
			h(rec, req)
			if rec.Code != 501 {
				t.Errorf("status=%d", rec.Code)
			}
		}()
	}
	wg.Wait()
	if calls.Load() != 0 {
		t.Fatal("unexpected upstream calls")
	}
}

func TestScopesAndInputBounds(t *testing.T) {
	key := strings.Repeat("x", 32)
	c := Config{Env: "sandbox", Base: "https://sbx.kra.go.ke", Mock: true, APIKeys: []string{key}, Scopes: map[string][]string{callerID(key): {"pin-checker-by-pin"}}}
	h := serviceHandler(c, &http.Client{}, &Limiter{hits: map[string][]time.Time{}})
	cases := []struct {
		service, body string
		code          int
	}{
		{"pin-checker-by-id", `{"consent":true,"payload":{}}`, 403},
		{"pin-checker-by-pin", `{"consent":true,"payload":{}} {}`, 422},
		{"pin-checker-by-pin", `{"consent":true,"payload":[]}`, 422},
		{"pin-checker-by-pin", strings.Repeat("x", maxRequestBytes+1), 413},
		{"pin-checker-by-pin", `{"consent":true,"payload":{},"extra":true}`, 422},
		{"pin-checker-by-pin", `{"consent":true,"payload":{}}`, 501},
	}
	for _, tc := range cases {
		req := httptest.NewRequest(http.MethodPost, "/v1/kra/"+tc.service, strings.NewReader(tc.body))
		req.Header.Set("X-API-Key", key)
		rec := httptest.NewRecorder()
		h(rec, req)
		if rec.Code != tc.code {
			t.Errorf("service %s: expected %d got %d", tc.service, tc.code, rec.Code)
		}
	}
}

func TestUnsafeConfigurationRejected(t *testing.T) {
	key := strings.Repeat("x", 32)
	c := Config{Env: "production", Base: "https://api.kra.go.ke", Key: "test", Secret: "test", APIKeys: []string{key}, Scopes: map[string][]string{callerID(key): {"pin-checker-by-id"}}}
	if validateConfig(c) == nil {
		t.Fatal("production must be blocked")
	}
	c.Env = "sandbox"
	if err := validateConfig(c); err != nil {
		t.Fatal(err)
	}
	c.Scopes = nil
	if validateConfig(c) == nil {
		t.Fatal("unscoped live keys must be rejected")
	}
}

func TestMappingAndResponseGuards(t *testing.T) {
	for _, path := range []string{"", "//example.com", "/../a", "/%2e%2e/a", "/a?b=x", "/a#fragment"} {
		if validPath(path) {
			t.Errorf("accepted unsafe path %s", path)
		}
	}
	if !validPath("/verified/path") {
		t.Fatal("normal relative path rejected")
	}
	for _, body := range []string{"[]", "null", "{", "{} {}"} {
		if _, err := boundedObject(strings.NewReader(body), 100); err == nil {
			t.Errorf("accepted %s", body)
		}
	}
	if _, err := boundedObject(strings.NewReader(`{"value":"long"}`), 4); err == nil {
		t.Fatal("over-limit body accepted")
	}
}
