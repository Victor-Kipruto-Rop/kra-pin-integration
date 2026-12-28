package main

import (
	"bytes"
	"encoding/json"
	"github.com/Victor-Kipruto-Rop/kra-pin-integration/languages/go/phase3_fixture"
	"strings"
	"testing"
)

func TestExactFramingAndDrain(t *testing.T) {
	var out bytes.Buffer
	n := phase3_fixture.MaxLineBytes
	input := strings.Repeat("x", n) + "\n" + strings.Repeat("x", n+1) + "\n" + strings.Repeat("x", n*3) + "\n" + "{}\n" + "{}"
	sizes := []int{}
	serve(strings.NewReader(input), &out, nil, func(line []byte) any { sizes = append(sizes, len(line)); return map[string]int{"size": len(line)} })
	want := []string{`{"size":8192}`, `{"error":"invalid"}`, `{"error":"invalid"}`, `{"size":2}`, `{"error":"invalid"}`}
	if strings.TrimSpace(out.String()) != strings.Join(want, "\n") {
		t.Fatalf("unexpected frame results %s", out.String())
	}
	if len(sizes) != 2 || sizes[0] != n || sizes[1] != 2 {
		t.Fatal("wrong callback frames")
	}
}
func TestEOFAndConfigFailure(t *testing.T) {
	var out bytes.Buffer
	serve(strings.NewReader(""), &out, nil, func([]byte) any { t.Fatal("empty stream dispatched"); return nil })
	if out.Len() != 0 {
		t.Fatal("empty EOF emitted response")
	}
	serve(strings.NewReader("{}\n{}"), &out, phase3_fixture.ErrUnavailable, func([]byte) any { t.Fatal("invalid config dispatched"); return nil })
	lines := strings.Split(strings.TrimSpace(out.String()), "\n")
	if len(lines) != 2 {
		t.Fatal("expected two responses")
	}
	var first, second phase3_fixture.ErrorResponse
	if json.Unmarshal([]byte(lines[0]), &first) != nil || json.Unmarshal([]byte(lines[1]), &second) != nil || first.Error != "unavailable" || second.Error != "invalid" {
		t.Fatal("wrong EOF/config failure semantics")
	}
}
