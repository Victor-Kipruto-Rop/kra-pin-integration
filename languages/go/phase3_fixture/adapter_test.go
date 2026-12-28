package phase3_fixture

import (
	"context"
	"encoding/json"
	"errors"
	"strings"
	"testing"
)

var digestA = strings.Repeat("a", 64)
var digestB = strings.Repeat("b", 64)

func ptr(v string) *string { return &v }

type fakeStore struct {
	decision                   Decision
	dispatchErr, finishErr     error
	finishes                   bool
	dispatchCalls, finishCalls int
	lastFinish                 Finish
}

func (s *fakeStore) Dispatch(_ context.Context, _ Dispatch) (Decision, error) {
	s.dispatchCalls++
	return s.decision, s.dispatchErr
}
func (s *fakeStore) Finish(_ context.Context, f Finish) (Finished, error) {
	s.finishCalls++
	s.lastFinish = f
	return Finished{s.finishes}, s.finishErr
}
func TestFixtureEnvironmentStrict(t *testing.T) {
	good := map[string]string{"KRA_PHASE3_FIXTURE": "1", "KRA_PHASE3_HOST": "127.0.0.1", "KRA_PHASE3_PORT": "5432", "KRA_PHASE3_DATABASE": "kra_phase3_fixture", "KRA_PHASE3_USER": "fixture_dispatch_login", "KRA_PHASE3_PASSWORD": "synthetic-ephemeral"}
	lookup := func(k string) string { return good[k] }
	if _, e := ConfigFromEnv(lookup, nil); e != nil {
		t.Fatal(e)
	}
	for k, values := range map[string][]string{"KRA_PHASE3_FIXTURE": {"", "true"}, "KRA_PHASE3_HOST": {"", "localhost", "192.0.2.1", "127.0.0.2"}, "KRA_PHASE3_PORT": {"", "0", "-1", "+5432", "05432", "65536", "5432/path"}, "KRA_PHASE3_DATABASE": {"", "postgres"}, "KRA_PHASE3_USER": {"", "postgres"}, "KRA_PHASE3_PASSWORD": {"", "\x00", strings.Repeat("x", 4097), strings.Repeat("é", 2049), string([]byte{0xff})}} {
		original := good[k]
		for _, value := range values {
			good[k] = value
			if _, e := ConfigFromEnv(lookup, nil); !errors.Is(e, ErrInvalid) {
				t.Errorf("bad %s accepted", k)
			}
		}
		good[k] = original
	}
	good["KRA_PHASE3_PASSWORD"] = strings.Repeat("é", 2048)
	if _, e := ConfigFromEnv(lookup, nil); e != nil {
		t.Fatal("4096-byte UTF8 password rejected")
	}
	if _, e := ConfigFromEnv(lookup, []string{"PGHOST=example.com"}); !errors.Is(e, ErrInvalid) {
		t.Fatal("ambient PG defaults allowed")
	}
}
func request() string {
	raw, _ := json.Marshal(map[string]any{"action": "dispatch", "credential": digestA, "operation": "kra:synthetic-operation", "context": digestA, "purpose": digestB, "idem_key": nil, "fingerprint": nil, "ticket": nil})
	return string(raw)
}
func TestStrictNDJSONDispatchAndFinish(t *testing.T) {
	f := &fakeStore{decision: Decision{"authorized", ptr(digestA)}, finishes: true}
	req := request()
	if out := Process(context.Background(), f, []byte(req)); out.(Decision).Decision != "authorized" {
		t.Fatal("valid dispatch failed")
	}
	base := f.dispatchCalls
	invalid := []string{
		"{}", "[]", req + " {}", strings.Replace(req, `"action":"dispatch"`, `"action":"dispatch","action":"dispatch"`, 1),
		strings.Replace(req, `"ticket":null`, `"ticket":12`, 1), strings.Replace(req, `"ticket":null`, `"ticket":"`+digestA+`"`, 1), strings.Replace(req, `"purpose":"`+digestB+`"`, `"purpose":null`, 1),
		strings.Replace(req, `"kra:synthetic-operation"`, `"kra:';drop"`, 1), strings.Replace(req, digestA, "short", 1),
		strings.Replace(req, `"action":"dispatch"`, `"action":"dispatch","extra":true`, 1), strings.Repeat("x", MaxLineBytes+1),
	}
	for i, raw := range invalid {
		out := Process(context.Background(), f, []byte(raw))
		if out != (ErrorResponse{"invalid"}) {
			t.Errorf("invalid input %d did not fail closed", i)
		}
	}
	if f.dispatchCalls != base {
		t.Fatal("invalid input reached store")
	}
	finish, _ := json.Marshal(map[string]string{"action": "finish", "tenant": digestA, "operation": "kra:synthetic-operation", "idem_key": digestA, "ticket": digestB, "state": "completed"})
	if out := Process(context.Background(), f, finish); out != (Finished{true}) {
		t.Fatal("valid finish failed")
	}
	if out := Process(context.Background(), f, []byte(strings.Replace(string(finish), "completed", "pending", 1))); out != (ErrorResponse{"invalid"}) {
		t.Fatal("bad state accepted")
	}
}
func TestDatabaseDecisionValidation(t *testing.T) {
	for _, result := range []Decision{{"unrecognized", nil}, {"authorized", nil}, {"reserved", ptr("short")}, {"denied", ptr(digestA)}} {
		f := &fakeStore{decision: result}
		if out := Process(context.Background(), f, []byte(request())); out != (ErrorResponse{"unavailable"}) {
			t.Fatal("invalid database result accepted")
		}
	}
	f := &fakeStore{dispatchErr: errors.New("internal error")}
	if out := Process(context.Background(), f, []byte(request())); out != (ErrorResponse{"unavailable"}) {
		t.Fatal("database error not hidden")
	}
	f = &fakeStore{decision: Decision{"invalid-idempotency", nil}}
	if out := Process(context.Background(), f, []byte(request())); out.(Decision).Decision != "invalid-idempotency" {
		t.Fatal("valid denial changed")
	}
}
func TestSyntheticBoundaryNeverInvokesDeniedOrPrior(t *testing.T) {
	d := Dispatch{digestA, "kra:synthetic-operation", digestA, digestB, ptr(digestA), ptr(digestB), ptr(digestB)}
	effects := 0
	effect := func(context.Context) error { effects++; return nil }
	for _, state := range []string{"unauthenticated", "denied", "rate-limited", "invalid-idempotency", "pending", "completed", "unknown", "reconciled-applied", "reconciled-not-applied", "conflict", "authorized"} {
		tenant := ptr(digestA)
		if state == "denied" || state == "unauthenticated" || state == "rate-limited" || state == "invalid-idempotency" {
			tenant = nil
		}
		f := &fakeStore{decision: Decision{state, tenant}}
		if _, e := RunSynthetic(context.Background(), f, d, true, effect); e != nil {
			t.Fatal(e)
		}
		if f.dispatchCalls != 1 || f.finishCalls != 0 || effects != 0 {
			t.Fatal("effect reached denied/prior state")
		}
	}
	f := &fakeStore{decision: Decision{"reserved", ptr(digestA)}, finishes: true}
	if _, e := RunSynthetic(context.Background(), f, d, true, effect); e != nil || effects != 1 || f.finishCalls != 1 || f.lastFinish.State != "completed" {
		t.Fatal("new reservation not finalized")
	}
	f = &fakeStore{decision: Decision{"reserved", ptr(digestA)}, finishes: true}
	if _, e := RunSynthetic(context.Background(), f, d, true, func(context.Context) error { effects++; return errors.New("synthetic unknown") }); !errors.Is(e, ErrUnavailable) || f.lastFinish.State != "unknown" || effects != 2 {
		t.Fatal("ambiguous effect not marked unknown")
	}
	f = &fakeStore{decision: Decision{"reserved", ptr(digestA)}, finishes: false}
	if _, e := RunSynthetic(context.Background(), f, d, true, effect); !errors.Is(e, ErrUnavailable) || effects != 3 || f.finishCalls != 1 {
		t.Fatal("unconfirmed finish not failed closed")
	}
	f = &fakeStore{decision: Decision{"authorized", ptr(digestA)}}
	if _, e := RunSynthetic(context.Background(), f, d, false, effect); e != nil || effects != 4 || f.finishCalls != 0 {
		t.Fatal("authorized read incorrect")
	}
}
