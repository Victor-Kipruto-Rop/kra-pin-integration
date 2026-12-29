#!/bin/sh
# Launch the explicit fixture-only Spring test classpath from a verified local test run.
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
m2=${MAVEN_REPO:-"$HOME/.m2/repository"}
(cd "$m2" && sha256sum -c "$root/phase3-fixture.sha256" >/dev/null)
report="$root/target/surefire-reports/TEST-ke.co.krapin.fixture.FixtureHttpTest.xml"
classpath=$(python3 - "$report" <<'PY'
import sys
import xml.etree.ElementTree as ET
root = ET.parse(sys.argv[1]).getroot()
matches = [p.get("value") for p in root.findall("./properties/property")
           if p.get("name") == "surefire.test.class.path"]
if len(matches) != 1 or not matches[0]:
    raise SystemExit("Run FixtureHttpTest before starting the isolated fixture")
print(matches[0])
PY
)
exec java -Xmx256m -cp "$classpath" ke.co.krapin.fixture.FixtureHttp
