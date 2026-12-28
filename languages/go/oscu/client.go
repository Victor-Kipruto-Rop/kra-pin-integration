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
	"sync"
	"time"
)

//go:embed etims_oscu_endpoints.json
var manifestBytes []byte

const tokenURL = "https://sbx.kra.go.ke/v1/token/generate?grant_type=client_credentials"
const apiBase = "https://sbx.kra.go.ke/etims-oscu/api/v1"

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

func (c *Client) tokenValue(ctx context.Context) (string, error) {
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.token != "" && time.Now().Before(c.tokenExpires.Add(-time.Minute)) {
		return c.token, nil
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, tokenURL, nil)
	if err != nil {
		return "", &OscuError{Code: "oscu_auth_failed", Message: "Could not build KRA token request"}
	}
	req.SetBasicAuth(c.key, c.secret)
	resp, err := c.http.Do(req)
	if err != nil {
		return "", &OscuError{Code: "oscu_auth_failed", Message: "Could not obtain KRA OSCU access token"}
	}
	defer resp.Body.Close()
	if resp.StatusCode == 401 {
		c.token = ""
		c.tokenExpires = time.Time{}
	}
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return "", &OscuError{Code: "oscu_auth_failed", Message: "KRA rejected OSCU token request"}
	}
	var body struct {
		AccessToken string `json:"access_token"`
		ExpiresIn   int    `json:"expires_in"`
	}
	raw, err := readBounded(resp.Body, 1<<20)
	if err != nil || json.Unmarshal(raw, &body) != nil || body.AccessToken == "" {
		return "", &OscuError{Code: "oscu_auth_failed", Message: "KRA returned an invalid OSCU token response"}
	}
	ttl := body.ExpiresIn
	if ttl <= 0 || ttl > 86400 {
		return "", &OscuError{Code: "oscu_auth_failed", Message: "Invalid synthetic token expiry"}
	}
	c.token, c.tokenExpires = body.AccessToken, time.Now().Add(time.Duration(ttl)*time.Second)
	return c.token, nil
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
	token, err := c.tokenValue(ctx)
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
