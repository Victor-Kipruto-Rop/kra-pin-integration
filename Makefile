.PHONY: validate tests
validate:
	python3 scripts/validate-catalog.py
	python3 scripts/validate-public-contract-inventory.py
	python3 scripts/validate-phase2-contracts.py
	python3 scripts/validate-oscu-contract.py
	python3 scripts/validate-phase4-oscu.py
	python3 scripts/validate-phase5-acceptance.py
	python3 scripts/validate-phase6-operations.py
	python3 scripts/validate-phase7-release.py
	python3 scripts/validate-container-bases.py

tests:
	bash scripts/ci-local.sh
