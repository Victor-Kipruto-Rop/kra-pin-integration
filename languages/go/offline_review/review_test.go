package offline_review

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func file(t *testing.T, name string) []byte {
	t.Helper()
	raw, e := os.ReadFile(filepath.Join("..", "..", "..", "contracts", name))
	if e != nil {
		t.Fatal(e)
	}
	return raw
}
func fixtureRegistry(t *testing.T) *Registry {
	t.Helper()
	r, e := LoadRegistry(file(t, "phase2-contract-review.json"))
	if e != nil {
		t.Fatal(e)
	}
	return r
}
func TestAllPortableVectors(t *testing.T) {
	r := fixtureRegistry(t)
	n, e := r.VerifyVectors(file(t, "fixtures/phase2-vectors.json"))
	if e != nil || n != 52 {
		t.Fatalf("vectors passed=%d error=%v", n, e)
	}
}
func TestInvalidRawFixtures(t *testing.T) {
	r := fixtureRegistry(t)
	req := []byte(`{"kraPin":"A000000000B"}`)
	rsp := []byte(`{"ResponseCode":"84000","Message":"Synthetic","Status":"OK","STATIONDATA":{"kraPin":"A000000000B","stationName":"Synthetic"}}`)
	cases := [][]byte{nil, []byte{0xff}, []byte(`[]`), []byte(`{"a":1,"a":2}`), []byte(strings.Repeat(" ", MaxBytes+1)), []byte(`{"x":"\uD800"}`), []byte(`{"x":"\uDC00"}`), []byte(`{"x":{"a":1,"a":2}}`), []byte(`{} {}`), []byte(`{"x":NaN}`)}
	for i, bad := range cases {
		if got := r.Evaluate("know-kra-tax-service-office", bad, 200, rsp)["outcome"]; got != "invalid_request" {
			t.Errorf("bad request %d accepted: %v", i, got)
		}
		if got := r.Evaluate("know-kra-tax-service-office", req, 200, bad)["outcome"]; got != "unrecognized_response" {
			t.Errorf("bad response %d accepted: %v", i, got)
		}
	}
	if got := r.Evaluate("unknown", nil, 0, nil)["outcome"]; got != "contract_unreviewed" {
		t.Fatal(got)
	}
}
func TestStrictStatusUnicodeAndDates(t *testing.T) {
	r := fixtureRegistry(t)
	req := []byte(`{"kraPin":"A000000000B"}`)
	rsp := []byte(`{"ResponseCode":"84000","Message":"Synthetic","Status":"OK","STATIONDATA":{"kraPin":"A000000000B","stationName":"Synthetic \uD83D\uDE00"}}`)
	for _, status := range []any{"200", true, float64(200), json.Number("200.0"), json.Number("2e2"), 201} {
		if got := r.Evaluate("know-kra-tax-service-office", req, status, rsp)["outcome"]; got != "unrecognized_response" {
			t.Errorf("accepted wrong status type")
		}
	}
	if got := r.Evaluate("know-kra-tax-service-office", req, 200, rsp)["outcome"]; got != "documented_positive_example" {
		t.Fatal("valid surrogate pair rejected", got)
	}
	template := `{"ResponseCode":"80000","Message":"Synthetic","Status":"OK","PIN_Details":{"PINNo":"A000000000B","TaxpayerName":"Synthetic","Trading_Business_Name":"Synthetic"},"ExciseLicenceDetails":[{"isSmallBrewer":"N","Status":"synthetic","ClassOfGoods":"synthetic","ExciseLicenceNo":"synthetic","DateOfIssue":"DATE"}]}`
	for _, date := range []string{"29/02/2025", "01/01/0000", "31/04/2026"} {
		bad := []byte(strings.Replace(template, "DATE", date, 1))
		if got := r.Evaluate("excise-license-checker-by-pin", []byte(`{"PINNo":"A000000000B"}`), 200, bad)["outcome"]; got != "unrecognized_response" {
			t.Error("accepted invalid date")
		}
	}
}
func TestFailClosedRegistry(t *testing.T) {
	raw := string(file(t, "phase2-contract-review.json"))
	for _, v := range []string{strings.Replace(raw, `"live_enabled": false`, `"live_enabled": true`, 1), strings.Replace(raw, `"additionalProperties": false`, `"additionalProperties": true`, 1), strings.Replace(raw, `"minLength": 1`, `"unknownKeyword": 1`, 1)} {
		if _, e := LoadRegistry([]byte(v)); e == nil {
			t.Fatal("unsafe registry accepted")
		}
	}
}
