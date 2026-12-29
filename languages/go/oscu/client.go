// Package oscu is an offline, synthetic-only fixture client for the direct OSCU inventory.
package oscu

import (
	"bytes"
	"context"
	_ "embed"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"regexp"
	"strconv"
	"sync"
	"time"
	"unicode/utf8"
)

//go:embed etims_oscu_endpoints.json
var manifestBytes []byte

const tokenURL = "https://sbx.kra.go.ke/v1/token/generate?grant_type=client_credentials"
const apiBase = "https://sbx.kra.go.ke/etims-oscu/api/v1"

const maxTokenBytes = 4096
const maxTokenResponseBytes = 16 << 10

var bearerToken = regexp.MustCompile(`^[A-Za-z0-9._~+/-]+=*$`)

type operation struct {
	ID      string   `json:"id"`
	Method  string   `json:"method"`
	Path    string   `json:"path"`
	Headers []string `json:"headers"`
	Mutates bool     `json:"mutates"`
}

type endpointManifest struct {
	Operations []operation `json:"operations"`
}

type OscuError struct {
	Code           string
	Message        string
	OutcomeUnknown bool
}

func (e *OscuError) Error() string { return e.Message }

// SyntheticTransport is an explicitly supplied fixture callback. Implementations
// must return synthetic responses without making network calls. Standard HTTP
// transports, nil clients and default clients are deliberately rejected.
type SyntheticTransport func(*http.Request) (*http.Response, error)

func (fn SyntheticTransport) RoundTrip(req *http.Request) (*http.Response, error) {
	return fn(req)
}

type Client struct {
	key, secret, appID string
	http               *http.Client
	operations         map[string]operation
	mu                 sync.Mutex
	token              string
	tokenExpires       time.Time
	tokenGeneration    uint64
}

func NewClient(key, secret, appID string, httpClient *http.Client) (*Client, error) {
	if key == "" || secret == "" || appID == "" {
		return nil, fmt.Errorf("OSCU consumer credentials and app ID are required")
	}
	if httpClient == nil {
		return nil, fmt.Errorf("explicit synthetic OSCU transport required")
	}
	transport, ok := httpClient.Transport.(SyntheticTransport)
	if !ok || transport == nil {
		return nil, fmt.Errorf("explicit synthetic OSCU transport required; no live/default HTTP transport")
	}
	// Never use or mutate the caller's client, follow redirects or apply its cookies.
	httpClient = &http.Client{
		Transport:     transport,
		Timeout:       20 * time.Second,
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	}
	var manifest endpointManifest
	if err := json.Unmarshal(manifestBytes, &manifest); err != nil {
		return nil, fmt.Errorf("invalid packaged OSCU manifest")
	}
	ops := make(map[string]operation, len(manifest.Operations))
	for _, op := range manifest.Operations {
		ops[op.ID] = op
	}
	return &Client{key: key, secret: secret, appID: appID, http: httpClient, operations: ops}, nil
}

func (c *Client) tokenValue(ctx context.Context) (string, uint64, error) {
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.token != "" && time.Now().Before(c.tokenExpires.Add(-time.Minute)) {
		return c.token, c.tokenGeneration, nil
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, tokenURL, nil)
	if err != nil {
		return "", 0, &OscuError{Code: "oscu_auth_failed", Message: "Could not build KRA token request"}
	}
	req.SetBasicAuth(c.key, c.secret)
	resp, err := c.http.Do(req)
	if err != nil {
		return "", 0, &OscuError{Code: "oscu_auth_failed", Message: "Could not obtain KRA OSCU access token"}
	}
	defer resp.Body.Close()
	if resp.StatusCode == 401 {
		c.token = ""
		c.tokenExpires = time.Time{}
	}
	if resp.StatusCode != http.StatusOK {
		return "", 0, &OscuError{Code: "oscu_auth_failed", Message: "KRA rejected OSCU token request"}
	}

	raw, err := readBounded(resp.Body, maxTokenResponseBytes)
	token, ttl, valid := parseToken(raw)
	if err != nil || !valid {
		return "", 0, &OscuError{Code: "oscu_auth_failed", Message: "KRA returned an invalid OSCU token response"}
	}
	c.token, c.tokenExpires = token, time.Now().Add(time.Duration(ttl)*time.Second)
	c.tokenGeneration++
	return c.token, c.tokenGeneration, nil
}

// parseToken validates only the fixture's token metadata, never a provider
// response contract. Duplicate JSON names at every object level (including escaped equivalents),
// ambiguous types, oversized or non-bearer-safe token strings fail closed.
func parseToken(raw []byte) (string, int, bool) {
	if len(raw) > maxTokenResponseBytes || !utf8.Valid(raw) {
		return "", 0, false
	}
	dec := json.NewDecoder(bytes.NewReader(raw))
	start, e := dec.Token()
	if e != nil || start != json.Delim('{') {
		return "", 0, false
	}
	fields := map[string]json.RawMessage{}
	for dec.More() {
		key, e := dec.Token()
		if e != nil {
			return "", 0, false
		}
		name, ok := key.(string)
		if !ok {
			return "", 0, false
		}
		if _, exists := fields[name]; exists {
			return "", 0, false
		}
		var value json.RawMessage
		if dec.Decode(&value) != nil {
			return "", 0, false
		}
		nested := json.NewDecoder(bytes.NewReader(value))
		nested.UseNumber()
		if !uniqueJSONValue(nested) || nested.Decode(new(any)) != io.EOF {
			return "", 0, false
		}
		fields[name] = value
	}
	end, e := dec.Token()
	if e != nil || end != json.Delim('}') || dec.Decode(new(any)) != io.EOF {
		return "", 0, false
	}
	var token string
	var ttl int
	if json.Unmarshal(fields["access_token"], &token) != nil ||
		len(token) == 0 || len(token) > maxTokenBytes || !bearerToken.MatchString(token) ||
		!parseExpiry(fields["expires_in"], &ttl) {
		return "", 0, false
	}
	return token, ttl, true
}

// Traverse every object and array; encoding/json's ordinary Unmarshal would
// silently apply last-value-wins semantics to duplicate fields. The input is
// already bounded to 16 KiB, including nesting.
func uniqueJSONValue(dec *json.Decoder) bool {
	token, e := dec.Token()
	if e != nil {
		return false
	}
	switch token {
	case json.Delim('{'):
		seen := map[string]bool{}
		for dec.More() {
			key, e := dec.Token()
			name, ok := key.(string)
			if e != nil || !ok || seen[name] {
				return false
			}
			seen[name] = true
			if !uniqueJSONValue(dec) {
				return false
			}
		}
		end, e := dec.Token()
		return e == nil && end == json.Delim('}')
	case json.Delim('['):
		for dec.More() {
			if !uniqueJSONValue(dec) {
				return false
			}
		}
		end, e := dec.Token()
		return e == nil && end == json.Delim(']')
	case json.Delim('}'), json.Delim(']'):
		return false
	default:
		return true
	}
}

// The public generic Authorization example uses a decimal string. For
// offline fixtures only, accept canonical decimal strings and JSON integers.
func parseExpiry(raw []byte, ttl *int) bool {
	if len(raw) == 0 {
		return false
	}
	if raw[0] == '"' {
		var decimal string
		if json.Unmarshal(raw, &decimal) != nil {
			return false
		}
		n, e := strconv.Atoi(decimal)
		if e != nil || strconv.Itoa(n) != decimal {
			return false
		}
		*ttl = n
	} else {
		n, e := strconv.Atoi(string(raw))
		if e != nil || strconv.Itoa(n) != string(raw) {
			return false
		}
		*ttl = n
	}
	return *ttl > 0 && *ttl <= 86400
}

// A stale in-flight 401 may not erase a newly refreshed token generation.
func (c *Client) invalidateToken(generation uint64) {
	c.mu.Lock()
	defer c.mu.Unlock()
	if generation == c.tokenGeneration {
		c.token = ""
		c.tokenExpires = time.Time{}
	}
}

// Invoke exercises one simulated operation. Mutations require explicit fixture confirmation.
// The client never automatically retries a request after it has been submitted.
func (c *Client) Invoke(ctx context.Context, operationID string, payload map[string]any, tenant map[string]string, confirmMutation bool) (json.RawMessage, error) {
	op, ok := c.operations[operationID]
	if !ok {
		return nil, fmt.Errorf("unknown OSCU operation ID")
	}
	if payload == nil {
		return nil, fmt.Errorf("payload must be a JSON object")
	}
	if op.Mutates && !confirmMutation {
		return nil, fmt.Errorf("operation may mutate KRA state; explicit confirmation required")
	}
	headers := map[string]string{"apigee_app_id": c.appID, "Accept": "application/json", "Content-Type": "application/json"}
	for _, name := range op.Headers {
		if name == "apigee_app_id" {
			continue
		}
		if tenant[name] == "" {
			return nil, fmt.Errorf("missing required OSCU context: %s", name)
		}
		headers[name] = tenant[name]
	}
	token, generation, err := c.tokenValue(ctx)
	if err != nil {
		return nil, err
	}
	encoded, err := json.Marshal(payload)
	if err != nil {
		return nil, fmt.Errorf("payload is not valid JSON")
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, apiBase+op.Path, bytes.NewReader(encoded))
	if err != nil {
		return nil, fmt.Errorf("could not build KRA OSCU request")
	}
	for k, v := range headers {
		req.Header.Set(k, v)
	}
	req.Header.Set("Authorization", "Bearer "+token)
	resp, err := c.http.Do(req)
	if err != nil {
		if op.Mutates {
			return nil, &OscuError{Code: "oscu_outcome_unknown", Message: "KRA OSCU request outcome is unknown; reconcile before resubmitting", OutcomeUnknown: true}
		}
		return nil, &OscuError{Code: "oscu_upstream_unreachable", Message: "Could not reach KRA OSCU"}
	}
	defer resp.Body.Close()
	if resp.StatusCode == 401 {
		c.invalidateToken(generation)
	}
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		if op.Mutates {
			return nil, &OscuError{Code: "oscu_outcome_unknown", Message: "OSCU simulated mutation returned an error; reconcile before resubmitting", OutcomeUnknown: true}
		}
		return nil, &OscuError{Code: "oscu_request_rejected", Message: fmt.Sprintf("KRA OSCU rejected request (HTTP %d)", resp.StatusCode)}
	}
	body, err := readBounded(resp.Body, 4<<20)
	if err != nil {
		if op.Mutates {
			return nil, &OscuError{Code: "oscu_outcome_unknown", Message: "KRA OSCU response could not be read; reconcile before resubmitting", OutcomeUnknown: true}
		}
		return nil, &OscuError{Code: "oscu_response_read_failed", Message: "Could not read KRA OSCU response"}
	}
	if len(bytes.TrimSpace(body)) == 0 {
		if op.Mutates {
			return nil, &OscuError{Code: "oscu_outcome_unknown", Message: "OSCU simulated mutation returned no response; reconcile before resubmitting", OutcomeUnknown: true}
		}
		return nil, &OscuError{Code: "oscu_invalid_response", Message: "OSCU simulated response empty"}
	}
	if !json.Valid(body) {
		if op.Mutates {
			return nil, &OscuError{Code: "oscu_outcome_unknown", Message: "KRA OSCU returned an invalid response; reconcile before resubmitting", OutcomeUnknown: true}
		}
		return nil, &OscuError{Code: "oscu_invalid_response", Message: "KRA OSCU returned non-JSON content"}
	}
	return json.RawMessage(body), nil
}

func readBounded(r io.Reader, limit int64) ([]byte, error) {
	raw, err := io.ReadAll(io.LimitReader(r, limit+1))
	if err != nil {
		return nil, err
	}
	if int64(len(raw)) > limit {
		return nil, fmt.Errorf("response exceeds limit")
	}
	return raw, nil
}
