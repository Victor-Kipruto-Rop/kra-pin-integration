package oscu

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"os"
	"reflect"
	"strings"
	"testing"
)

// The source collection contains request examples, not formal schemas or
// response contracts. Only its shared, deliberately synthetic projection is used.
type exampleCase struct {
	ID      string         `json:"id"`
	Method  string         `json:"method"`
	Path    string         `json:"path"`
	Headers []string       `json:"headers"`
	Mutates bool           `json:"mutates"`
	Payload map[string]any `json:"payload"`
}
type examples struct {
	Scope      string        `json:"scope"`
	BaseURL    string        `json:"base_url"`
	Operations []exampleCase `json:"operations"`
}

func phase4Examples(t *testing.T) examples {
	t.Helper()
	raw, e := os.ReadFile("../../../contracts/fixtures/phase4-oscu-examples.json")
	if e != nil {
		t.Fatal(e)
	}
	var fixture examples
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.UseNumber()
	if e = dec.Decode(&fixture); e != nil {
		t.Fatal(e)
	}
	if fixture.Scope != "offline-example-shape-only" || fixture.BaseURL != apiBase || len(fixture.Operations) != 23 {
		t.Fatal("unexpected example inventory")
	}
	seen := map[string]bool{}
	writes := 0
	for _, op := range fixture.Operations {
		if seen[op.ID] || op.ID == "" || op.Method != "POST" || op.Payload == nil {
			t.Fatal("invalid fixture inventory")
		}
		seen[op.ID] = true
		if op.Mutates {
			writes++
		}
	}
	if writes != 11 {
		t.Fatal("unexpected mutation inventory")
	}
	return fixture
}
func fixtureContext() map[string]string {
	// Deliberately chosen test-only values, not taxpayer identifiers. Even
	// examples containing literal publisher headers do not become authorization.
	return map[string]string{"tin": "fixture-subject", "bhfId": "fixture-branch", "cmcKey": "fixture-device", "apigee_app_id": "fixture-caller-override-not-used"}
}
func syntheticResponse(r *http.Request, status int, body string) *http.Response {
	return &http.Response{StatusCode: status, Header: make(http.Header), Body: io.NopCloser(strings.NewReader(body)), Request: r}
}
func checkExampleRequest(t *testing.T, r *http.Request, fixture examples, op exampleCase) {
	t.Helper()
	if r.Method != op.Method || r.URL.String() != fixture.BaseURL+op.Path || r.Header.Get("Authorization") != "Bearer fixture-token" || r.Header.Get("Content-Type") != "application/json" || r.Header.Get("Accept") != "application/json" {
		t.Fatal("example method, path, auth or media type mismatch")
	}
	expected := map[string]string{"apigee_app_id": "fixture-app"}
	context := fixtureContext()
	for _, header := range op.Headers {
		if header != "apigee_app_id" {
			expected[header] = context[header]
		}
	}
	for _, header := range []string{"tin", "bhfId", "cmcKey", "apigee_app_id"} {
		if r.Header.Get(header) != expected[header] || (expected[header] != "" && len(r.Header.Values(header)) != 1) {
			t.Fatalf("context header mismatch for %s", header)
		}
	}
	var payload map[string]any
	dec := json.NewDecoder(r.Body)
	dec.UseNumber()
	if e := dec.Decode(&payload); e != nil || dec.Decode(new(any)) != io.EOF || !reflect.DeepEqual(payload, op.Payload) {
		t.Fatal("redacted example payload shape or value changed")
	}
}
func TestPhase4ExampleShapes(t *testing.T) {
	fixture := phase4Examples(t)
	for _, op := range fixture.Operations {
		t.Run(op.ID, func(t *testing.T) {
			tokenCalls, opCalls := 0, 0
			client, e := NewClient("fixture-key", "fixture-secret", "fixture-app", &http.Client{Transport: SyntheticTransport(func(r *http.Request) (*http.Response, error) {
				if r.URL.String() == tokenURL {
					tokenCalls++
					key, secret, ok := r.BasicAuth()
					if r.Method != "GET" || !ok || key != "fixture-key" || secret != "fixture-secret" {
						t.Fatal("synthetic token authentication mismatch")
					}
					return syntheticResponse(r, 200, `{"access_token":"fixture-token","expires_in":3600}`), nil
				}
				opCalls++
				checkExampleRequest(t, r, fixture, op)
				return syntheticResponse(r, 200, `{"mock":true}`), nil
			})})
			if e != nil {
				t.Fatal(e)
			}
			manifest, ok := client.operations[op.ID]
			if !ok || manifest.Method != op.Method || manifest.Path != op.Path || manifest.Mutates != op.Mutates || !reflect.DeepEqual(manifest.Headers, op.Headers) {
				t.Fatal("manifest disagrees with public redacted example")
			}
			contextValues := fixtureContext()
			if op.Mutates {
				if _, e = client.Invoke(context.Background(), op.ID, op.Payload, contextValues, false); e == nil || tokenCalls != 0 || opCalls != 0 {
					t.Fatal("missing mutation confirmation reached transport")
				}
			}
			for _, name := range op.Headers {
				if name == "apigee_app_id" {
					continue
				}
				without := fixtureContext()
				delete(without, name)
				if _, e = client.Invoke(context.Background(), op.ID, op.Payload, without, op.Mutates); e == nil || tokenCalls != 0 || opCalls != 0 {
					t.Fatalf("missing context %s reached transport", name)
				}
			}
			out, e := client.Invoke(context.Background(), op.ID, op.Payload, contextValues, op.Mutates)
			if e != nil || string(out) != `{"mock":true}` || tokenCalls != 1 || opCalls != 1 {
				t.Fatal("example fixture invocation failed")
			}
		})
	}
}
func TestPhase4AllMutationUncertaintiesNeverReplay(t *testing.T) {
	fixture := phase4Examples(t)
	cases := []struct {
		name           string
		status         int
		body           string
		transportError bool
	}{
		{"unauthorized", 401, `{}`, false},
		{"rate-limited", 429, `{}`, false},
		{"upstream-error", 503, `{}`, false},
		{"redirect", 307, `{}`, false},
		{"malformed-json", 200, "not-json", false},
		{"empty", 200, "", false},
		{"oversized", 200, strings.Repeat("x", (4<<20)+1), false},
		{"transport-error", 0, "", true},
	}
	for _, op := range fixture.Operations {
		if !op.Mutates {
			continue
		}
		for _, failure := range cases {
			t.Run(op.ID+"/"+failure.name, func(t *testing.T) {
				tokenCalls, opCalls := 0, 0
				client, e := NewClient("fixture-key", "fixture-secret", "fixture-app", &http.Client{Transport: SyntheticTransport(func(r *http.Request) (*http.Response, error) {
					if r.URL.String() == tokenURL {
						tokenCalls++
						return syntheticResponse(r, 200, `{"access_token":"fixture-token","expires_in":3600}`), nil
					}
					opCalls++
					checkExampleRequest(t, r, fixture, op)
					if failure.transportError {
						return nil, errors.New("synthetic transport failed")
					}
					response := syntheticResponse(r, failure.status, failure.body)
					if failure.status == 307 {
						response.Header.Set("Location", "https://fixture.invalid/never-follow")
					}
					return response, nil
				})})
				if e != nil {
					t.Fatal(e)
				}
				out, e := client.Invoke(context.Background(), op.ID, op.Payload, fixtureContext(), true)
				var unknown *OscuError
				if len(out) != 0 || !errors.As(e, &unknown) || unknown.Code != "oscu_outcome_unknown" || !unknown.OutcomeUnknown || tokenCalls != 1 || opCalls != 1 {
					t.Fatal("ambiguous mutation was not blocked without replay")
				}
			})
		}
	}
}
