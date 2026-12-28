import test, { before, after } from 'node:test';
import assert from 'node:assert/strict';
import { createHash, randomBytes } from 'node:crypto';
process.env.PROXY_API_KEYS = 'ci-test-key';
process.env.KRA_MOCK = 'true';
process.env.KRA_ENVIRONMENT = 'sandbox';
process.env.REQUIRE_CONSENT = 'true';
let server, services, base;
before(async () => {
    ({ server, services } = await import('./server.js'));
    await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
    base = `http://127.0.0.1:${server.address().port}`;
});
after(async () => { if (server?.listening)
    await new Promise((resolve, reject) => server.close(e => e ? reject(e) : resolve())); });
const headers = { 'content-type': 'application/json', 'x-api-key': 'ci-test-key' };
test('JavaScript catalog contains exactly 22 services', () => assert.equal(Object.keys(services).length, 22));
test('health is available', async () => { const r = await fetch(base + '/health'); assert.equal(r.status, 200); });
test('unknown service is rejected', async () => { const r = await fetch(base + '/v1/kra/not-a-service', { method: 'POST', headers, body: JSON.stringify({ consent: true, payload: {} }) }); assert.equal(r.status, 404); });
test('catalog requires API key', async () => { const r = await fetch(base + '/v1/kra/pin-checker-by-pin', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ consent: true, payload: {} }) }); assert.equal(r.status, 401); });
test('catalog requires explicit consent', async () => { const r = await fetch(base + '/v1/kra/pin-checker-by-pin', { method: 'POST', headers, body: JSON.stringify({ consent: false, payload: {} }) }); assert.equal(r.status, 400); });
test('mutating service requires idempotency key', async () => { const r = await fetch(base + '/v1/kra/nil-return-filing', { method: 'POST', headers, body: JSON.stringify({ consent: true, payload: {} }) }); assert.equal(r.status, 400); });
test('unimplemented mock operation fails closed', async () => { const r = await fetch(base + '/v1/kra/pin-checker-by-pin', { method: 'POST', headers, body: JSON.stringify({ consent: true, payload: {} }) }); assert.equal(r.status, 501); });
test('mock PIN works; malformed consent and body stay private', async () => {
    const url = base + '/v1/pin/verify';
    const ok = await fetch(url, { method: 'POST', headers, body: JSON.stringify({ consent: true, pin: 'A000000000B' }) });
    assert.equal(ok.status, 200);
    assert.equal((await ok.json()).found, true);
    assert.equal(ok.headers.get('cache-control'), 'no-store');
    const invalid = await fetch(url, { method: 'POST', headers, body: JSON.stringify({ consent: 'true', pin: 'A000000000B' }) });
    assert.equal(invalid.status, 400);
    const oversized = await fetch(url, { method: 'POST', headers, body: 'x'.repeat(65537) });
    assert.equal(oversized.status, 413);
});
test('live gate blocks duplicate filings without external call and enforces scopes', async () => {
    const { createServer, loadConfig } = await import('./server.js');
    const key = randomBytes(32).toString('hex'), hash = createHash('sha256').update(key).digest('hex');
    const config = loadConfig({ KRA_MOCK: 'false', PROXY_API_KEYS: key, KRA_PIN_CONSUMER_KEY: 'fake', KRA_PIN_CONSUMER_SECRET: 'fake', PROXY_API_KEY_SCOPES_JSON: JSON.stringify({ [hash]: ['nil-return-filing', 'authorization'] }) });
    let calls = 0;
    const transport = async () => { calls++; return new Response(JSON.stringify({ access_token: 'fake-no-disclose', expires_in: 3600 })); };
    const s = createServer(config, transport);
    await new Promise(r => s.listen(0, '127.0.0.1', r));
    const b = 'http://127.0.0.1:' + s.address().port;
    const h = { 'content-type': 'application/json', 'x-api-key': key, 'idempotency-key': 'synthetic-idem-key' };
    const post = (id) => fetch(b + '/v1/kra/' + id, { method: 'POST', headers: h, body: JSON.stringify({ consent: true, payload: {} }) });
    try {
        const [a, c] = await Promise.all([post('nil-return-filing'), post('nil-return-filing')]);
        assert.equal(a.status, 501);
        assert.equal(c.status, 501);
        assert.equal(calls, 0);
        assert.equal((await post('pin-checker-by-pin')).status, 403);
        const reply = await post('authorization');
        assert.equal(reply.status, 200);
        assert.equal(calls, 1);
        assert.deepEqual(await reply.json(), { authorized: true, token_type: 'Bearer' });
        assert.equal((await post('authorization')).status, 200);
        assert.equal(calls, 1);
        assert.throws(() => loadConfig({ KRA_ENVIRONMENT: 'production' }));
    }
    finally {
        await new Promise(r => s.close(() => r()));
    }
});

test('fixture flags cannot activate normal catalog routes', async () => {
    const { createServer, loadConfig } = await import('./server.js');
    const config = loadConfig({ KRA_MOCK: 'true', PROXY_API_KEYS: 'normal-key', KRA_PHASE3_FIXTURE: '1', KRA_PHASE3_HTTP: '1' });
    let calls = 0;
    const forbidden = async () => { calls++; throw Error('provider disabled'); };
    const s = createServer(config, forbidden);
    await new Promise(resolve => s.listen(0, '127.0.0.1', resolve));
    const url = 'http://127.0.0.1:' + s.address().port + '/v1/kra/nil-return-filing';
    const send = (key) => fetch(url, { method: 'POST', headers: { 'content-type': 'application/json', 'x-api-key': key,
            'idempotency-key': 'fixture-immutable-key' }, body: JSON.stringify({ consent: true, payload: {} }) });
    try {
        assert.equal((await send('fixture-key-' + 'a'.repeat(64))).status, 401);
        assert.equal((await send('normal-key')).status, 501);
        assert.equal(calls, 0);
    }
    finally {
        await new Promise(r => s.close(() => r()));
    }
});
