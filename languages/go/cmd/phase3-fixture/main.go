// Command phase3-fixture runs the strictly local synthetic acceptance adapter.
package main

import (
	"bufio"
	"context"
	"encoding/json"
	"github.com/Victor-Kipruto-Rop/kra-pin-integration/languages/go/phase3_fixture"
	"io"
	"os"
)

func main() {
	config, err := phase3_fixture.ConfigFromEnv(os.Getenv, os.Environ())
	var db *phase3_fixture.Adapter
	if err == nil {
		db, err = phase3_fixture.Open(config)
	}
	if db != nil {
		defer db.Close()
	}
	serve(os.Stdin, os.Stdout, err, func(line []byte) any { return phase3_fixture.Process(context.Background(), db, line) })
}

// Serve one exact LF-terminated bounded frame at a time, including an error
// for a nonempty unterminated final frame. Drain over-limit input to the next
// delimiter without interpreting any prefix as a valid request.
func serve(input io.Reader, output io.Writer, configErr error, process func([]byte) any) {
	reader := bufio.NewReaderSize(input, phase3_fixture.MaxLineBytes+1)
	writer := json.NewEncoder(output)
	for {
		line, readErr := reader.ReadSlice('\n')
		tooLarge := readErr == bufio.ErrBufferFull
		if tooLarge {
			for readErr == bufio.ErrBufferFull {
				_, readErr = reader.ReadSlice('\n')
			}
		}
		if !tooLarge && len(line) == 0 && readErr == io.EOF {
			return
		}
		var answer any
		if tooLarge || readErr != nil || len(line) == 0 || line[len(line)-1] != '\n' {
			answer = phase3_fixture.Failure(phase3_fixture.ErrInvalid)
		} else if configErr != nil {
			answer = phase3_fixture.Failure(configErr)
		} else {
			answer = process(line[:len(line)-1])
		}
		if writer.Encode(answer) != nil {
			return
		}
		if readErr != nil {
			return
		}
	}
}
