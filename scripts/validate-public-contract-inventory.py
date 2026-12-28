#!/usr/bin/env python3
"""Static validation of public documentation inventory. Never issues network requests."""
import json
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
catalog = json.loads((ROOT/'contracts/kra-services.json').read_text())
inventory = json.loads((ROOT/'contracts/public-contract-inventory.json').read_text())
ids = [entry['id'] for entry in inventory['services']]
assert len(ids) == len(set(ids)) == 22 and set(ids) == {s['id'] for s in catalog['services']}
for service in inventory['services']:
    url = urlsplit(service['documentation_url'])
    assert url.scheme == 'https' and url.netloc == 'developer.go.ke' and url.path.startswith('/apis/')
    assert service['sandbox_base'] == 'https://sbx.kra.go.ke'
    assert service['live_enabled'] is False and service['status'] == 'documentation_observed_only'
    for endpoint in service['observed_endpoints']:
        assert endpoint['method'] in {'GET','POST'}
        path = endpoint['path']
        assert path.startswith('/') and not path.startswith('//') and '://' not in path and '..' not in path
        assert all(ord(c) < 128 and not c.isspace() for c in path)
print('22 official documentation records validated; zero live taxpayer operations enabled')
