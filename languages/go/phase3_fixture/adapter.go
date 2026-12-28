// Package phase3_fixture is a synthetic-only, local PostgreSQL acceptance
// adapter. It must not be wired to the public HTTP server or real KRA traffic.
package phase3_fixture

import (
	"bytes"
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"io"
	"net"
	"net/url"
	"regexp"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/lib/pq"
)

const MaxLineBytes = 8192

var (
	ErrInvalid     = errors.New("invalid")
	ErrUnavailable = errors.New("unavailable")
	digest         = regexp.MustCompile(`^[0-9a-f]{64}$`)
	op             = regexp.MustCompile(`^(kra|oscu):[a-z0-9-]{1,96}$`)
)

type Config struct{ port, password string }

// ConfigFromEnv accepts only an explicitly enabled, ephemeral loopback fixture
// database. lib/pq supports PG* defaults: reject them to avoid any hidden DSN.
func ConfigFromEnv(lookup func(string) string, environ []string) (Config, error) {
	for _, entry := range environ {
		key, _, _ := strings.Cut(entry, "=")
		if strings.HasPrefix(key, "PG") {
			return Config{}, ErrInvalid
		}
	}
	if lookup("KRA_PHASE3_FIXTURE") != "1" || lookup("KRA_PHASE3_HOST") != "127.0.0.1" ||
		lookup("KRA_PHASE3_DATABASE") != "kra_phase3_fixture" || lookup("KRA_PHASE3_USER") != "fixture_dispatch_login" {
		return Config{}, ErrInvalid
	}
	port := lookup("KRA_PHASE3_PORT")
	n, e := strconv.Atoi(port)
	if e != nil || n < 1 || n > 65535 || strconv.Itoa(n) != port {
		return Config{}, ErrInvalid
	}
	password := lookup("KRA_PHASE3_PASSWORD")
	if len(password) == 0 || len(password) > 4096 || strings.ContainsRune(password, 0) || !utf8.ValidString(password) {
		return Config{}, ErrInvalid
	}
	return Config{port, password}, nil
}
func Open(c Config) (*Adapter, error) {
	if c.port == "" || c.password == "" {
		return nil, ErrInvalid
	}
	dsn := url.URL{Scheme: "postgres", User: url.UserPassword("fixture_dispatch_login", c.password), Host: net.JoinHostPort("127.0.0.1", c.port), Path: "/kra_phase3_fixture"}
	q := dsn.Query()
	q.Set("sslmode", "disable")
	q.Set("connect_timeout", "5")
	q.Set("statement_timeout", "10000")
	q.Set("application_name", "kra_go_phase3_fixture")
	dsn.RawQuery = q.Encode()
	connector, e := pq.NewConnector(dsn.String())
	if e != nil {
		return nil, ErrUnavailable
	}
	db := sql.OpenDB(connector)
	db.SetMaxOpenConns(2)
	db.SetMaxIdleConns(1)
	db.SetConnMaxIdleTime(time.Minute)
	return &Adapter{db}, nil
}

type Adapter struct{ db *sql.DB }

func (a *Adapter) Close() error { return a.db.Close() }

type Dispatch struct {
	Credential, Operation, Context, Purpose string
	IdemKey, Fingerprint, Ticket            *string
}
type Finish struct{ Tenant, Operation, IdemKey, Ticket, State string }
type Decision struct {
	Decision string  `json:"decision"`
	Tenant   *string `json:"tenant"`
}
type Finished struct {
	Finished bool `json:"finished"`
}
type ErrorResponse struct {
	Error string `json:"error"`
}

func Failure(err error) ErrorResponse {
	if errors.Is(err, ErrInvalid) {
		return ErrorResponse{"invalid"}
	}
	return ErrorResponse{"unavailable"}
}
func validDigest(s string) bool    { return digest.MatchString(s) }
func validOperation(s string) bool { return op.MatchString(s) }
func validOptional(s *string) bool { return s == nil || validDigest(*s) }
func (d Dispatch) valid() bool {
	if !validDigest(d.Credential) || !validOperation(d.Operation) || !validDigest(d.Context) || !validDigest(d.Purpose) {
		return false
	}
	allNull := d.IdemKey == nil && d.Fingerprint == nil && d.Ticket == nil
	allDigests := d.IdemKey != nil && d.Fingerprint != nil && d.Ticket != nil
	return (allNull || allDigests) && validOptional(d.IdemKey) && validOptional(d.Fingerprint) && validOptional(d.Ticket)
}
func (f Finish) valid() bool {
	return validDigest(f.Tenant) && validOperation(f.Operation) && validDigest(f.IdemKey) && validDigest(f.Ticket) && (f.State == "completed" || f.State == "unknown")
}
func nullable(s *string) any {
	if s == nil {
		return nil
	}
	return *s
}
func (d Decision) valid() bool {
	switch d.Decision {
	case "unauthenticated", "denied", "invalid-idempotency", "rate-limited":
		return d.Tenant == nil
	case "authorized", "reserved", "pending", "completed", "unknown", "reconciled-applied", "reconciled-not-applied", "conflict":
		return d.Tenant != nil && validDigest(*d.Tenant)
	}
	return false
}
func (a *Adapter) Dispatch(ctx context.Context, d Dispatch) (Decision, error) {
	if !d.valid() {
		return Decision{}, ErrInvalid
	}
	ctx, cancel := context.WithTimeout(ctx, 15*time.Second)
	defer cancel()
	var decision string
	var tenant sql.NullString
	// Explicit casts select the security-definer migration overload. No inputs
	// are interpolated into SQL, including domain values.
	e := a.db.QueryRowContext(ctx, `SELECT decision, tenant::text FROM kra_fixture.dispatch(
 $1::kra_fixture.digest,$2::kra_fixture.operation,$3::kra_fixture.digest,$4::kra_fixture.digest,
 $5::kra_fixture.digest,$6::kra_fixture.digest,$7::kra_fixture.digest)`,
		d.Credential, d.Operation, d.Context, d.Purpose, nullable(d.IdemKey), nullable(d.Fingerprint), nullable(d.Ticket)).Scan(&decision, &tenant)
	if e != nil {
		return Decision{}, ErrUnavailable
	}
	out := Decision{Decision: decision}
	if tenant.Valid {
		out.Tenant = &tenant.String
	}
	if !out.valid() {
		return Decision{}, ErrUnavailable
	}
	return out, nil
}
func (a *Adapter) Finish(ctx context.Context, f Finish) (Finished, error) {
	if !f.valid() {
		return Finished{}, ErrInvalid
	}
	ctx, cancel := context.WithTimeout(ctx, 15*time.Second)
	defer cancel()
	var finished bool
	e := a.db.QueryRowContext(ctx, `SELECT kra_fixture.finish(
 $1::kra_fixture.digest,$2::kra_fixture.operation,$3::kra_fixture.digest,$4::kra_fixture.digest,$5::text)`,
		f.Tenant, f.Operation, f.IdemKey, f.Ticket, f.State).Scan(&finished)
	if e != nil {
		return Finished{}, ErrUnavailable
	}
	return Finished{finished}, nil
}

// fixtureStore is deliberately narrow; no provider can be reached through it.
type fixtureStore interface {
	Dispatch(context.Context, Dispatch) (Decision, error)
	Finish(context.Context, Finish) (Finished, error)
}

// RunSynthetic is an offline fixture-only service boundary. The operation's
// mutation policy must be trusted by its caller, not selected by request data.
// No provider callback is present in the CLI/server. A failed finalization
// leaves a pending/unknown reservation blocked; the effect is never retried.
func RunSynthetic(ctx context.Context, store fixtureStore, d Dispatch, mutates bool, effect func(context.Context) error) (Decision, error) {
	if !d.valid() || effect == nil {
		return Decision{}, ErrInvalid
	}
	result, e := store.Dispatch(ctx, d)
	if e != nil {
		return Decision{}, ErrUnavailable
	}
	if !result.valid() {
		return Decision{}, ErrUnavailable
	}
	if (!mutates && result.Decision != "authorized") || (mutates && result.Decision != "reserved") {
		return result, nil
	}
	if mutates && (d.IdemKey == nil || d.Fingerprint == nil || d.Ticket == nil) {
		return Decision{}, ErrUnavailable
	}
	effectErr := effect(ctx)
	if mutates {
		state := "completed"
		if effectErr != nil {
			state = "unknown"
		}
		finished, e := store.Finish(ctx, Finish{*result.Tenant, d.Operation, *d.IdemKey, *d.Ticket, state})
		if e != nil || !finished.Finished {
			return Decision{}, ErrUnavailable
		}
	}
	if effectErr != nil {
		return Decision{}, ErrUnavailable
	}
	return result, nil
}

func decodeObject(raw []byte) (map[string]json.RawMessage, error) {
	if len(raw) == 0 || len(raw) > MaxLineBytes || !utf8.Valid(raw) {
		return nil, ErrInvalid
	}
	dec := json.NewDecoder(bytes.NewReader(raw))
	start, e := dec.Token()
	if e != nil || start != json.Delim('{') {
		return nil, ErrInvalid
	}
	out := map[string]json.RawMessage{}
	for dec.More() {
		token, e := dec.Token()
		if e != nil {
			return nil, ErrInvalid
		}
		key, ok := token.(string)
		if !ok {
			return nil, ErrInvalid
		}
		if _, exists := out[key]; exists {
			return nil, ErrInvalid
		}
		var value json.RawMessage
		if dec.Decode(&value) != nil {
			return nil, ErrInvalid
		}
		out[key] = value
	}
	end, e := dec.Token()
	if e != nil || end != json.Delim('}') {
		return nil, ErrInvalid
	}
	if _, e := dec.Token(); e != io.EOF {
		return nil, ErrInvalid
	}
	return out, nil
}
func exact(m map[string]json.RawMessage, keys ...string) bool {
	if len(m) != len(keys) {
		return false
	}
	for _, key := range keys {
		if _, ok := m[key]; !ok {
			return false
		}
	}
	return true
}
func field(m map[string]json.RawMessage, key string) (string, error) {
	raw := m[key]
	if len(raw) == 0 || raw[0] != '"' {
		return "", ErrInvalid
	}
	var s string
	if json.Unmarshal(raw, &s) != nil {
		return "", ErrInvalid
	}
	return s, nil
}
func optional(m map[string]json.RawMessage, key string) (*string, error) {
	if bytes.Equal(m[key], []byte("null")) {
		return nil, nil
	}
	s, e := field(m, key)
	if e != nil {
		return nil, e
	}
	return &s, nil
}

// Process strictly parses a single local synthetic NDJSON request and returns
// only a decision, finish flag or generic error. It cannot invoke a provider.
func Process(ctx context.Context, store fixtureStore, raw []byte) any {
	m, e := decodeObject(raw)
	if e != nil {
		return Failure(e)
	}
	action, e := field(m, "action")
	if e != nil {
		return Failure(e)
	}
	switch action {
	case "dispatch":
		if !exact(m, "action", "credential", "operation", "context", "purpose", "idem_key", "fingerprint", "ticket") {
			return Failure(ErrInvalid)
		}
		credential, e1 := field(m, "credential")
		operation, e2 := field(m, "operation")
		subject, e3 := field(m, "context")
		purpose, e4 := field(m, "purpose")
		idem, e5 := optional(m, "idem_key")
		fingerprint, e6 := optional(m, "fingerprint")
		ticket, e7 := optional(m, "ticket")
		if e1 != nil || e2 != nil || e3 != nil || e4 != nil || e5 != nil || e6 != nil || e7 != nil {
			return Failure(ErrInvalid)
		}
		d := Dispatch{credential, operation, subject, purpose, idem, fingerprint, ticket}
		if !d.valid() {
			return Failure(ErrInvalid)
		}
		result, e := store.Dispatch(ctx, d)
		if e != nil {
			return Failure(e)
		}
		if !result.valid() {
			return Failure(ErrUnavailable)
		}
		return result
	case "finish":
		if !exact(m, "action", "tenant", "operation", "idem_key", "ticket", "state") {
			return Failure(ErrInvalid)
		}
		tenant, e1 := field(m, "tenant")
		operation, e2 := field(m, "operation")
		idem, e3 := field(m, "idem_key")
		ticket, e4 := field(m, "ticket")
		state, e5 := field(m, "state")
		if e1 != nil || e2 != nil || e3 != nil || e4 != nil || e5 != nil {
			return Failure(ErrInvalid)
		}
		f := Finish{tenant, operation, idem, ticket, state}
		if !f.valid() {
			return Failure(ErrInvalid)
		}
		result, e := store.Finish(ctx, f)
		if e != nil {
			return Failure(e)
		}
		return result
	default:
		return Failure(ErrInvalid)
	}
}
