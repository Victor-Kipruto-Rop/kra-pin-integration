// Package offline_review evaluates the three bounded public-example projections.
// It deliberately contains no network, credentials, or provider integration.
package offline_review

import (
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"regexp"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"
)

const MaxBytes = 65536
const version = "2026-12-28.fixture.1"

var invalid = errors.New("invalid fixture")
var allowed = map[string]string{
	"fetch-taxpayer-obligations":    "obligation-list",
	"know-kra-tax-service-office":   "station",
	"excise-license-checker-by-pin": "excise-list",
}

type schema struct {
	kind                           string
	disabled                       bool
	properties                     map[string]*schema
	required                       []string
	items                          *schema
	maxItems, minLength, maxLength int
	pattern                        *regexp.Regexp
	enum                           []string
	hasConst                       bool
	constant                       string
}
type service struct {
	request, response, negative *schema
	projection                  string
}
type Registry struct{ services map[string]service }

// Go's standard decoder replaces invalid escaped surrogates. Reject those first
// so malformed Unicode cannot silently become a valid fixture value.
func validStrings(raw []byte) bool {
	inString := false
	for i := 0; i < len(raw); i++ {
		c := raw[i]
		if !inString {
			if c == '"' {
				inString = true
			}
			continue
		}
		if c == '"' {
			inString = false
			continue
		}
		if c != '\\' {
			continue
		}
		i++
		if i >= len(raw) {
			return false
		}
		if raw[i] != 'u' {
			continue
		}
		if i+4 >= len(raw) {
			return false
		}
		n, e := strconv.ParseUint(string(raw[i+1:i+5]), 16, 16)
		if e != nil {
			return false
		}
		i += 4
		if n >= 0xdc00 && n <= 0xdfff {
			return false
		}
		if n >= 0xd800 && n <= 0xdbff {
			if i+6 >= len(raw) || raw[i+1] != '\\' || raw[i+2] != 'u' {
				return false
			}
			lower, e := strconv.ParseUint(string(raw[i+3:i+7]), 16, 16)
			if e != nil || lower < 0xdc00 || lower > 0xdfff {
				return false
			}
			i += 6
		}
	}
	return !inString
}
func parseValue(d *json.Decoder, depth int) (any, error) {
	if depth > 128 {
		return nil, invalid
	}
	token, e := d.Token()
	if e != nil {
		return nil, invalid
	}
	delim, isDelim := token.(json.Delim)
	if !isDelim {
		return token, nil
	}
	switch delim {
	case '{':
		out := map[string]any{}
		for d.More() {
			k, e := d.Token()
			if e != nil {
				return nil, invalid
			}
			key, ok := k.(string)
			if !ok {
				return nil, invalid
			}
			if _, exists := out[key]; exists {
				return nil, invalid
			}
			v, e := parseValue(d, depth+1)
			if e != nil {
				return nil, e
			}
			out[key] = v
		}
		end, e := d.Token()
		if e != nil || end != json.Delim('}') {
			return nil, invalid
		}
		return out, nil
	case '[':
		out := []any{}
		for d.More() {
			v, e := parseValue(d, depth+1)
			if e != nil {
				return nil, e
			}
			out = append(out, v)
		}
		end, e := d.Token()
		if e != nil || end != json.Delim(']') {
			return nil, invalid
		}
		return out, nil
	}
	return nil, invalid
}
func decode(raw []byte) (map[string]any, error) {
	if len(raw) == 0 || len(raw) > MaxBytes || !utf8.Valid(raw) || !validStrings(raw) {
		return nil, invalid
	}
	d := json.NewDecoder(bytes.NewReader(raw))
	d.UseNumber()
	v, e := parseValue(d, 0)
	if e != nil {
		return nil, e
	}
	if _, e = d.Token(); e != io.EOF {
		return nil, invalid
	}
	out, ok := v.(map[string]any)
	if !ok {
		return nil, invalid
	}
	return out, nil
}
func intValue(v any) (int, bool) {
	if i, ok := v.(int); ok {
		return i, true
	}
	n, ok := v.(json.Number)
	if !ok {
		return 0, false
	}
	i, e := strconv.Atoi(string(n))
	return i, e == nil
}
func stringArray(v any) ([]string, bool) {
	a, ok := v.([]any)
	if !ok {
		return nil, false
	}
	out := []string{}
	seen := map[string]bool{}
	for _, v := range a {
		s, ok := v.(string)
		if !ok || seen[s] {
			return nil, false
		}
		out = append(out, s)
		seen[s] = true
	}
	return out, true
}
func schemaFor(v any) (*schema, error) {
	if b, ok := v.(bool); ok && !b {
		return &schema{disabled: true}, nil
	}
	m, ok := v.(map[string]any)
	if !ok {
		return nil, invalid
	}
	kind, ok := m["type"].(string)
	if !ok {
		return nil, invalid
	}
	keys := map[string]map[string]bool{
		"object": {"type": true, "properties": true, "required": true, "additionalProperties": true},
		"array":  {"type": true, "items": true, "maxItems": true},
		"string": {"type": true, "minLength": true, "maxLength": true, "pattern": true, "enum": true, "const": true},
	}
	permitted, ok := keys[kind]
	if !ok {
		return nil, invalid
	}
	for k := range m {
		if !permitted[k] {
			return nil, invalid
		}
	}
	s := &schema{kind: kind, maxLength: MaxBytes}
	switch kind {
	case "object":
		closed, ok := m["additionalProperties"].(bool)
		if !ok || closed {
			return nil, invalid
		}
		props, ok := m["properties"].(map[string]any)
		if !ok {
			return nil, invalid
		}
		s.properties = map[string]*schema{}
		for k, v := range props {
			child, e := schemaFor(v)
			if e != nil {
				return nil, e
			}
			s.properties[k] = child
		}
		s.required, ok = stringArray(m["required"])
		if !ok {
			return nil, invalid
		}
		for _, k := range s.required {
			if _, ok := s.properties[k]; !ok {
				return nil, invalid
			}
		}
	case "array":
		s.maxItems, ok = intValue(m["maxItems"])
		if !ok || s.maxItems < 0 {
			return nil, invalid
		}
		var e error
		s.items, e = schemaFor(m["items"])
		if e != nil {
			return nil, e
		}
	case "string":
		for _, b := range []struct {
			k   string
			dst *int
		}{{"minLength", &s.minLength}, {"maxLength", &s.maxLength}} {
			if v, exists := m[b.k]; exists {
				*b.dst, ok = intValue(v)
				if !ok || *b.dst < 0 {
					return nil, invalid
				}
			}
		}
		if s.minLength > s.maxLength {
			return nil, invalid
		}
		if v, exists := m["pattern"]; exists {
			p, ok := v.(string)
			if !ok {
				return nil, invalid
			}
			var e error
			s.pattern, e = regexp.Compile(`\A(?:` + p + `)\z`)
			if e != nil {
				return nil, invalid
			}
		}
		if v, exists := m["enum"]; exists {
			s.enum, ok = stringArray(v)
			if !ok {
				return nil, invalid
			}
		}
		if v, exists := m["const"]; exists {
			s.hasConst = true
			s.constant, ok = v.(string)
			if !ok {
				return nil, invalid
			}
		}
	}
	return s, nil
}
func (s *schema) matches(v any) bool {
	if s == nil || s.disabled {
		return false
	}
	switch s.kind {
	case "object":
		m, ok := v.(map[string]any)
		if !ok {
			return false
		}
		for _, k := range s.required {
			if _, ok := m[k]; !ok {
				return false
			}
		}
		for k, v := range m {
			child, ok := s.properties[k]
			if !ok || !child.matches(v) {
				return false
			}
		}
		return true
	case "array":
		a, ok := v.([]any)
		if !ok || len(a) > s.maxItems {
			return false
		}
		for _, item := range a {
			if !s.items.matches(item) {
				return false
			}
		}
		return true
	case "string":
		str, ok := v.(string)
		if !ok || strings.TrimSpace(str) == "" {
			return false
		}
		n := utf8.RuneCountInString(str)
		if n < s.minLength || n > s.maxLength {
			return false
		}
		for _, r := range str {
			if r < 32 || (r >= 127 && r <= 159) || (r >= 0xd800 && r <= 0xdfff) {
				return false
			}
		}
		if s.pattern != nil && !s.pattern.MatchString(str) {
			return false
		}
		if s.hasConst && str != s.constant {
			return false
		}
		if s.enum != nil {
			for _, item := range s.enum {
				if str == item {
					return true
				}
			}
			return false
		}
		return true
	}
	return false
}

// LoadRegistry validates the closed, versioned schema subset. Unknown or
// live-enabled entries never become a reviewed example.
func LoadRegistry(raw []byte) (*Registry, error) {
	root, e := decode(raw)
	if e != nil || root["version"] != version {
		return nil, invalid
	}
	entries, ok := root["services"].([]any)
	if !ok || len(entries) != 22 {
		return nil, invalid
	}
	out := &Registry{services: map[string]service{}}
	seen := map[string]bool{}
	for _, entry := range entries {
		m, ok := entry.(map[string]any)
		if !ok {
			return nil, invalid
		}
		id, ok := m["id"].(string)
		if !ok || id == "" || seen[id] {
			return nil, invalid
		}
		seen[id] = true
		live, ok := m["live_enabled"].(bool)
		if !ok || live {
			return nil, invalid
		}
		if m["review_status"] != "example_shape_testable" {
			continue
		}
		projection, ok := m["projection"].(string)
		if !ok || allowed[id] != projection {
			return nil, invalid
		}
		req, e := schemaFor(m["request"])
		if e != nil || req.kind != "object" {
			return nil, invalid
		}
		rsp, e := schemaFor(m["response"])
		if e != nil || rsp.kind != "object" {
			return nil, invalid
		}
		var neg *schema
		if raw, exists := m["negative_response"]; exists {
			neg, e = schemaFor(raw)
			if e != nil {
				return nil, e
			}
		}
		out.services[id] = service{req, rsp, neg, projection}
	}
	if len(out.services) != len(allowed) {
		return nil, invalid
	}
	return out, nil
}
func result(outcome string) map[string]any {
	return map[string]any{"outcome": outcome, "synthetic": true}
}
func object(v any) map[string]any { m, _ := v.(map[string]any); return m }
func array(v any) []any           { a, _ := v.([]any); return a }
func stringVal(v any) string      { s, _ := v.(string); return s }

func project(s service, req, body map[string]any) (map[string]any, error) {
	switch s.projection {
	case "obligation-list":
		items := array(body["ObligationsList"])
		if items == nil {
			return nil, invalid
		}
		seen := map[string]bool{}
		out := []any{}
		for _, val := range items {
			item := object(val)
			id := stringVal(item["obligationId"])
			name := stringVal(item["obligationName"])
			kind := stringVal(item["obligationType"])
			if id == "" || name == "" || (kind != "NRM" && kind != "SPL") || seen[id] {
				return nil, invalid
			}
			seen[id] = true
			out = append(out, map[string]any{"id": id, "name": name, "type": kind})
		}
		return map[string]any{"obligations": out, "subject_echo_verified": false}, nil
	case "station":
		station := object(body["STATIONDATA"])
		subject := stringVal(req["kraPin"])
		name := stringVal(station["stationName"])
		if subject == "" || name == "" || stringVal(station["kraPin"]) != subject {
			return nil, invalid
		}
		return map[string]any{"station_name": name, "subject_echo_verified": true}, nil
	case "excise-list":
		details := object(body["PIN_Details"])
		subject := stringVal(req["PINNo"])
		if subject == "" || stringVal(details["PINNo"]) != subject {
			return nil, invalid
		}
		seen := map[string]bool{}
		out := []any{}
		items := array(body["ExciseLicenceDetails"])
		if items == nil {
			return nil, invalid
		}
		for _, val := range items {
			item := object(val)
			id := stringVal(item["ExciseLicenceNo"])
			goods := stringVal(item["ClassOfGoods"])
			brewer := stringVal(item["isSmallBrewer"])
			if id == "" || goods == "" || (brewer != "Y" && brewer != "N") || seen[id] {
				return nil, invalid
			}
			seen[id] = true
			d, e := time.Parse("02/01/2006", stringVal(item["DateOfIssue"]))
			if e != nil || d.Year() < 1 {
				return nil, invalid
			}
			out = append(out, map[string]any{"class_of_goods": goods, "issue_date": d.Format("2006-01-02"), "small_brewer": brewer == "Y"})
		}
		return map[string]any{"licence_records": out, "subject_echo_verified": true}, nil
	}
	return nil, invalid
}

// Evaluate accepts only local fixture bytes. Status is intentionally typed as
// any so the JSON-number lexical representation is checked, not coerced.
func (r *Registry) Evaluate(id string, request []byte, status any, response []byte) map[string]any {
	s, ok := r.services[id]
	if !ok {
		return result("contract_unreviewed")
	}
	req, e := decode(request)
	if e != nil || !s.request.matches(req) {
		return result("invalid_request")
	}
	number, ok := intValue(status)
	if !ok || number != 200 {
		return result("unrecognized_response")
	}
	body, e := decode(response)
	if e != nil {
		return result("unrecognized_response")
	}
	if s.negative.matches(body) {
		return result("documented_negative_example")
	}
	if !s.response.matches(body) {
		return result("unrecognized_response")
	}
	data, e := project(s, req, body)
	if e != nil {
		return result("unrecognized_response")
	}
	out := result("documented_positive_example")
	out["data"] = data
	return out
}

// VerifyVectors compares observed native Go results to the portable expected
// outcomes, without executing another implementation or printing fixture data.
func (r *Registry) VerifyVectors(raw []byte) (int, error) {
	root, e := decode(raw)
	if e != nil || root["version"] != version || root["synthetic_only"] != true {
		return 0, invalid
	}
	vectors, ok := root["vectors"].([]any)
	if !ok || len(vectors) == 0 {
		return 0, invalid
	}
	seen := map[string]bool{}
	for i, v := range vectors {
		m, ok := v.(map[string]any)
		if !ok {
			return i, invalid
		}
		id, ok := m["id"].(string)
		if !ok || id == "" || seen[id] {
			return i, invalid
		}
		seen[id] = true
		service, ok := m["service"].(string)
		if !ok {
			return i, invalid
		}
		req, ok := m["request_json"].(string)
		if !ok {
			return i, invalid
		}
		rsp, ok := m["response_json"].(string)
		if !ok {
			return i, invalid
		}
		observed := r.Evaluate(service, []byte(req), m["http_status"], []byte(rsp))
		got, e := json.Marshal(observed)
		if e != nil {
			return i, invalid
		}
		want, e := json.Marshal(m["expected"])
		if e != nil || !bytes.Equal(got, want) {
			return i, errors.New("fixture mismatch")
		}
	}
	return len(vectors), nil
}
