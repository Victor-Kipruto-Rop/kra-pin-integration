#!/usr/bin/env bash
# Complete synthetic acceptance. Missing runtime fails instead of passing a skip.
set -euo pipefail
cd "$(dirname "$0")/.."
command -v python3 >/dev/null
for tool in go mvn java node npm php composer bundle cargo dotnet; do command -v "$tool" >/dev/null || { echo "Required tool unavailable: $tool" >&2; exit 1; }; done
python3 scripts/validate-catalog.py
python3 scripts/validate-public-contract-inventory.py
python3 scripts/validate-phase2-contracts.py
python3 scripts/validate-oscu-contract.py
python3 scripts/validate-phase4-oscu.py
python3 scripts/validate-phase5-acceptance.py
python3 scripts/validate-phase6-operations.py
python3 scripts/validate-phase7-release.py
python3 scripts/validate-container-bases.py
python3 -m unittest discover -s scripts/tests -p test_container_bases.py
python3 -m unittest discover -s scripts/tests -p "test_phase7_*.py"
(cd server && python3 -m ruff check . && KRA_REQUIRE_REDIS_FIXTURE=1 python3 -m pytest -q)
(cd languages/python && python3 -m pytest -q)
python3 scripts/run-contract.py --legacy --cwd server -- python3 -m uvicorn app.asgi:app --host 127.0.0.1 --port '{port}'
work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
(cd languages/go && go test -race ./... && go vet ./... && go build -o "$work/kra-go" .)
python3 scripts/run-contract.py --cwd languages/go -- "$work/kra-go"
(cd languages/java && mvn -B package)
python3 scripts/run-contract.py --legacy --cwd languages/java -- java -jar target/kra-pin-service-1.0.0.jar
(cd languages/javascript && npm ci --ignore-scripts && npm test && node fixture-review/conformance.js && npm audit --audit-level high)
python3 scripts/run-contract.py --legacy --cwd languages/javascript -- node src/server.js
(cd languages/typescript && npm ci --ignore-scripts && npm test && cmp dist/oscu-client.js ../javascript/src/oscu-client.js && cmp dist/oscu-client.test.js ../javascript/src/oscu-client.test.js && node_modules/.bin/tsc -p fixture-review/tsconfig.json && node dist/fixture-review/conformance.js && cmp dist/fixture-review/conformance.js ../javascript/fixture-review/conformance.js && npm audit --audit-level high)
python3 scripts/run-contract.py --legacy --cwd languages/typescript -- node dist/server.js
(cd languages/php && composer install --no-interaction && composer audit --locked && composer test)
python3 scripts/run-contract.py --legacy --cwd languages/php -- php -S '127.0.0.1:{port}' -t public public/index.php
(cd languages/ruby && BUNDLE_FROZEN=true bundle install && bundle exec rspec)
python3 scripts/run-contract.py --legacy --cwd languages/ruby -- bundle exec rackup -o 127.0.0.1 -p '{port}'
(cd languages/rust && cargo fmt --check && cargo test --locked && cargo build --release --locked && python3 tests/smoke.py)
python3 scripts/run-contract.py --legacy --cwd languages/rust -- ./target/release/kra-proxy
(cd languages/dotnet && dotnet build -c Release && dotnet run --project tests/OscuSmoke/OscuSmoke.csproj -c Release && dotnet run --project tests/Phase2Review/Phase2Review.csproj -c Release && python3 tests/smoke.py)
python3 scripts/run-contract.py --legacy --cwd languages/dotnet -- dotnet bin/Release/net10.0/KraProxy.dll
echo 'All synthetic language contract checks passed. No production or KRA certification implied.'
