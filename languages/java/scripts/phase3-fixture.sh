#!/bin/sh
# Launch previously compiled *test* fixture CLI with exactly the reviewed jars.
# No credentials in command-line arguments. This never starts a database.
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
m2=${MAVEN_REPO:-"$HOME/.m2/repository"}
m2=$(CDPATH= cd -- "$m2" && pwd)
test -f "$root/target/test-classes/ke/co/krapin/fixture/FixtureCli.class" || {
    printf '%s\n' 'Compile the Java test fixtures first (mvn test-compile).' >&2
    exit 1
}
# Avoid contaminating NDJSON stdout or leaking paths in ordinary success.
(cd "$m2" && sha256sum -c "$root/phase3-fixture.sha256" >/dev/null)
classpath="$root/target/test-classes"
while read -r digest relative; do
    classpath="$classpath:$m2/$relative"
done < "$root/phase3-fixture.sha256"
exec java -cp "$classpath" ke.co.krapin.fixture.FixtureCli
