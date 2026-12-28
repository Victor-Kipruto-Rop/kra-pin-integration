package main

import (
	"bytes"
	"crypto/sha256"
	"crypto/subtle"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"log"
	"net/http"
	"net/url"
	"os"
	"strings"
	"sync"
	"time"
)

const maxRequestBytes = 64 << 10

type Config struct {
	Env, Base, Key, Secret string
	Mock                   bool
	APIKeys                []string
	Paths, Methods         map[string]string
	Scopes                 map[string][]string
}
type Token struct {
	Value   string
	Expires time.Time
}

var tokenCache = struct {
	sync.Mutex
	m map[string]Token
}{m: map[string]Token{}}
var serviceMutates = map[string]bool{
	"authorization": false, "pin-checker-by-pin": false, "pin-checker-by-id": false,
	"fetch-taxpayer-obligations": false, "know-kra-tax-service-office": false,
	"tax-compliance-certificate-application": true, "tax-compliance-certificate-checker": false,
	"vat-exemption-checker": false, "it-exemption-checker": false, "nil-return-filing": true,
	"tot-return-filing": true, "income-tax-withholding-prn-generation": true,
	"vat-withholding-prn-generation": true, "rental-withholding-prn-generation": true,
	"excise-license-checker-by-pin": false, "excise-license-checker-by-certificate-number": false,
	"customs-declaration-status-checker": false, "customs-tax-calculator": false,
	"import-certificate-checker-by-pin": false, "import-certificate-checker-by-cert-number": false,
	"invoice-checker": false, "etims-oscu-integrator-automated-testing": true,
}

func env(k, d string) string {
	if v := os.Getenv(k); v != "" {
		return v
	}
	return d
}

func validateConfig(c Config) error {
	if c.Env != "sandbox" && c.Env != "production" {
		return errors.New("KRA_ENVIRONMENT must be sandbox or production")
	}
	// A template cannot prove KRA approval, tenant identity, or durable distributed writes.
	if c.Env == "production" {
		return errors.New("production disabled pending verified KRA contracts and authorization controls")
	}
	if !c.Mock && (c.Key == "" || c.Secret == "") {
		return errors.New("KRA credentials required when mock mode is disabled")
	}
	valid := false
	for _, k := range c.APIKeys {
		k = strings.TrimSpace(k)
		if k == "" {
			continue
		}
		valid = true
		if !c.Mock && len(k) < 32 {
			return errors.New("sandbox live proxy keys must contain at least 32 characters")
		}
		if !c.Mock && len(c.Scopes[callerID(k)]) == 0 {
			return errors.New("each live proxy key requires explicit service scopes")
		}
	}
	if !valid {
		return errors.New("PROXY_API_KEYS required")
	}
	for _, services := range c.Scopes {
		for _, service := range services {
			if _, ok := serviceMutates[service]; !ok {
				return errors.New("unknown API key service scope")
			}
		}
	}
	return nil
}

func loadConfig() Config {
	e := env("KRA_ENVIRONMENT", "sandbox")
	base := "https://sbx.kra.go.ke"
	if e == "production" {
		base = "https://api.kra.go.ke"
	}
	rawMock := env("KRA_MOCK", "true")
	if rawMock != "true" && rawMock != "false" {
		log.Fatal("KRA_MOCK must be true or false")
	}
	c := Config{Env: e, Base: base, Key: os.Getenv("KRA_PIN_CONSUMER_KEY"), Secret: os.Getenv("KRA_PIN_CONSUMER_SECRET"), Mock: rawMock == "true", APIKeys: strings.Split(os.Getenv("PROXY_API_KEYS"), ",")}
	if err := json.Unmarshal([]byte(env("KRA_SERVICE_PATHS_JSON", "{}")), &c.Paths); err != nil {
		log.Fatal("invalid KRA_SERVICE_PATHS_JSON")
	}
	if err := json.Unmarshal([]byte(env("KRA_SERVICE_METHODS_JSON", "{}")), &c.Methods); err != nil {
		log.Fatal("invalid KRA_SERVICE_METHODS_JSON")
	}
	if err := json.Unmarshal([]byte(env("PROXY_API_KEY_SCOPES_JSON", "{}")), &c.Scopes); err != nil {
		log.Fatal("invalid PROXY_API_KEY_SCOPES_JSON")
	}
	if err := validateConfig(c); err != nil {
		log.Fatal(err)
	}
	return c
}

func write(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("X-Content-Type-Options", "nosniff")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}
func errorBody(code, message string) map[string]any {
	return map[string]any{"error": map[string]string{"code": code, "message": message}}
}
func authorized(c Config, key string) bool {
	if key == "" {
		return false
	}
	matched := 0
	for _, candidate := range c.APIKeys {
		candidate = strings.TrimSpace(candidate)
		matched |= subtle.ConstantTimeCompare([]byte(candidate), []byte(key))
	}
	return matched == 1
}
func callerID(key string) string {
	sum := sha256.Sum256([]byte(key))
	return hex.EncodeToString(sum[:])
}
func serviceAuthorized(c Config, key, service string) bool {
	if c.Mock && len(c.Scopes) == 0 {
		return true
	}
	for _, candidate := range c.Scopes[callerID(key)] {
		if candidate == service {
			return true
		}
	}
	return false
}

type Limiter struct {
	mu   sync.Mutex
	hits map[string][]time.Time
}

func (l *Limiter) allow(key string) bool {
	l.mu.Lock()
	defer l.mu.Unlock()
	now := time.Now()
	q := []time.Time{}
	for _, t := range l.hits[key] {
		if now.Sub(t) < time.Minute {
			q = append(q, t)
		}
	}
	if len(q) >= 30 {
		return false
	}
	l.hits[key] = append(q, now)
	return true
}

// Never follow a redirect with upstream credentials.
func upstreamDo(client *http.Client, req *http.Request) (*http.Response, error) {
	isolated := *client
	isolated.CheckRedirect = func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }
	return isolated.Do(req)
}
func boundedObject(body io.Reader, limit int64) (map[string]any, error) {
	raw, err := io.ReadAll(io.LimitReader(body, limit+1))
	if err != nil {
		return nil, err
	}
	if int64(len(raw)) > limit {
		return nil, errors.New("response too large")
	}
	var data map[string]any
	if err = json.Unmarshal(raw, &data); err != nil || data == nil {
		return nil, errors.New("expected JSON response object")
	}
	return data, nil
}
func tokenKey(c Config) string { return callerID(c.Base + "\x00" + c.Key + "\x00" + c.Secret) }
func getToken(c Config, client *http.Client) (string, error) {
	tokenCache.Lock()
	defer tokenCache.Unlock()
	cacheKey := tokenKey(c)
	if t, ok := tokenCache.m[cacheKey]; ok && t.Expires.After(time.Now().Add(time.Minute)) {
		return t.Value, nil
	}
	req, err := http.NewRequest("GET", c.Base+"/v1/token/generate?grant_type=client_credentials", nil)
	if err != nil {
		return "", err
	}
	req.SetBasicAuth(c.Key, c.Secret)
	resp, err := upstreamDo(client, req)
	if err != nil {
		return "", err
	}
	defer resp.Body.Close()
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return "", errors.New("KRA authorization failed")
	}
	data, err := boundedObject(resp.Body, 1<<20)
	if err != nil {
		return "", err
	}
	value, _ := data["access_token"].(string)
	if value == "" {
		return "", errors.New("KRA authorization response missing token")
	}
	ttl := 3600 * time.Second
	if n, ok := data["expires_in"].(float64); ok && n > 0 && n <= 86400 {
		ttl = time.Duration(n) * time.Second
	}
	tokenCache.m[cacheKey] = Token{value, time.Now().Add(ttl)}
	return value, nil
}

func validPath(path string) bool {
	if !strings.HasPrefix(path, "/") || strings.HasPrefix(path, "//") || strings.ContainsAny(path, "\\?#%") {
		return false
	}
	for _, segment := range strings.Split(path, "/") {
		if segment == "." || segment == ".." {
			return false
		}
	}
	u, err := url.Parse(path)
	return err == nil && !u.IsAbs() && u.Host == "" && u.Path == path
}
func invoke(c Config, client *http.Client, service string, payload map[string]any) (int, any, error) {
	mutates, known := serviceMutates[service]
	if !known {
		return 404, errorBody("unknown_service", "Unknown KRA service"), nil
	}
	if c.Mock {
		return 501, errorBody("mock_service_not_implemented", "No fabricated mock response; configure verified KRA sandbox mapping"), nil
	}
	// Absolute gate, including synthetic requests: never send a write until durable
	// idempotency and outcome reconciliation can be enforced across replicas.
	if mutates {
		return 501, errorBody("write_disabled", "Mutating operation disabled pending durable idempotency and verified KRA outcomes"), nil
	}
	if c.Env != "sandbox" || c.Base != "https://sbx.kra.go.ke" {
		return 501, errorBody("service_base_not_configured", "Only the approved HTTPS sandbox origin is enabled"), nil
	}
	if service == "authorization" {
		if _, err := getToken(c, client); err != nil {
			return 0, nil, err
		}
		return 200, map[string]any{"authorized": true, "token_type": "Bearer"}, nil
	}
	path := c.Paths[service]
	if !validPath(path) {
		return 501, errorBody("service_not_configured", "No verified KRA endpoint mapping configured"), nil
	}
	method := strings.ToUpper(c.Methods[service])
	if method != "GET" && method != "POST" {
		return 501, errorBody("method_not_configured", "An explicit verified GET or POST mapping is required"), nil
	}
	// Mapped paths alone do not establish response schemas, subject authorization,
	// consent evidence or business-level success semantics. No raw response relay.
	return 501, errorBody("contract_unverified", "Service disabled pending verified request/response contract and taxpayer authorization"), nil
}

func serviceHandler(c Config, client *http.Client, limiter *Limiter) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPost {
			write(w, 405, errorBody("method_not_allowed", "POST required"))
			return
		}
		if len(r.Header.Values("X-API-Key")) != 1 {
			write(w, 401, errorBody("unauthorized", "Invalid or missing X-API-Key"))
			return
		}
		key := r.Header.Get("X-API-Key")
		if !authorized(c, key) {
			write(w, 401, errorBody("unauthorized", "Invalid or missing X-API-Key"))
			return
		}
		if !limiter.allow(callerID(key)) {
			w.Header().Set("Retry-After", "60")
			write(w, 429, errorBody("rate_limit", "Rate limit exceeded"))
			return
		}
		service := strings.TrimPrefix(r.URL.Path, "/v1/kra/")
		mutates, ok := serviceMutates[service]
		if !ok {
			write(w, 404, errorBody("unknown_service", "Unknown KRA service"))
			return
		}
		if !serviceAuthorized(c, key, service) {
			write(w, 403, errorBody("forbidden", "API key not scoped to this service"))
			return
		}
		bodyBytes, err := io.ReadAll(http.MaxBytesReader(w, r.Body, maxRequestBytes))
		if err != nil {
			var tooLarge *http.MaxBytesError
			if errors.As(err, &tooLarge) {
				write(w, 413, errorBody("request_too_large", "Request too large"))
			} else {
				write(w, 400, errorBody("invalid_body", "Request body could not be read"))
			}
			return
		}
		var body struct {
			Consent bool           `json:"consent"`
			Payload map[string]any `json:"payload"`
		}
		dec := json.NewDecoder(bytes.NewReader(bodyBytes))
		dec.UseNumber()
		dec.DisallowUnknownFields()
		if dec.Decode(&body) != nil || dec.Decode(new(any)) != io.EOF {
			write(w, 422, errorBody("invalid_json", "Invalid JSON"))
			return
		}
		if !body.Consent {
			write(w, 400, errorBody("consent_required", "consent must be true"))
			return
		}
		if body.Payload == nil {
			write(w, 422, errorBody("invalid_payload", "payload must be a JSON object"))
			return
		}
		idem := r.Header.Get("Idempotency-Key")
		if mutates && (len(idem) < 16 || len(idem) > 128 || len(r.Header.Values("Idempotency-Key")) != 1) {
			write(w, 400, errorBody("idempotency_required", "Idempotency-Key (16-128 chars) is required"))
			return
		}
		status, data, err := invoke(c, client, service, body.Payload)
		if err != nil {
			write(w, 502, errorBody("upstream_error", "KRA service request failed"))
			return
		}
		write(w, status, data)
	}
}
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
