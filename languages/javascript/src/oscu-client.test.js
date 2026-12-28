import test from 'node:test';
import assert from 'node:assert/strict';
import { DirectOscuClient } from './oscu-client.js';

test('registry contains all 23 direct OSCU operations', () => {
  const client = new DirectOscuClient({ consumerKey: 'key', consumerSecret: 'secret', appId: 'app', fetchImpl: async () => { throw new Error('network disabled'); } });
  assert.equal(client.operations.size, 23);
});

test('unknown operation fails before network', async () => {
  let called = false;
  const client = new DirectOscuClient({ consumerKey: 'key', consumerSecret: 'secret', appId: 'app', fetchImpl: async () => { called = true; } });
  await assert.rejects(client.invoke('not-real', {}, {}), /Unknown OSCU/);
  assert.equal(called, false);
});

test('mutating operation requires explicit confirmation before network', async () => {
  let called = false;
  const client = new DirectOscuClient({ consumerKey: 'key', consumerSecret: 'secret', appId: 'app', fetchImpl: async () => { called = true; } });
  await assert.rejects(client.invoke('save-item', {}, { tin: 'P1', bhfId: '00', cmcKey: 'x' }), /confirmation/);
  assert.equal(called, false);
});

test('read-only call uses fixed sandbox host and expected headers', async () => {
  const calls = [];
  const fetchImpl = async (url, options) => {
    calls.push({ url, options });
    if (url.includes('/v1/token/generate')) return { ok: true, json: async () => ({ access_token: 'sandbox-token', expires_in: 3600 }) };
    return { ok: true, status: 200, text: async () => '{"ok":true}' };
  };
  const client = new DirectOscuClient({ consumerKey: 'key', consumerSecret: 'secret', appId: 'app', fetchImpl });
  const result = await client.invoke('branch-list', {}, { tin: 'P123', bhfId: '00', cmcKey: 'branch-secret' });
  assert.deepEqual(result, { ok: true });
  assert.equal(calls[0].url, 'https://sbx.kra.go.ke/v1/token/generate?grant_type=client_credentials');
  assert.equal(calls[1].url, 'https://sbx.kra.go.ke/etims-oscu/api/v1/branchList');
  assert.equal(calls[1].options.headers.Authorization, 'Bearer sandbox-token');
  assert.equal(calls[1].options.headers.apigee_app_id, 'app');
});


test('mutating 5xx and malformed responses are marked as unknown outcomes', async () => {
  for (const operationResponse of [
    { ok: false, status: 503, text: async () => '{"error":"temporary"}' },
    { ok: true, status: 200, text: async () => 'not-json' },
    { ok: true, status: 200, text: async () => '' },
    { ok: false, status: 401, text: async () => '{}' },
    { ok: false, status: 429, text: async () => '{}' },
    { ok: true, status: 200, text: async () => 'x'.repeat(65537) },
  ]) {
    const fetchImpl = async (url) => url.includes('/v1/token/generate')
      ? { ok: true, json: async () => ({ access_token: 'token', expires_in: 3600 }) }
      : operationResponse;
    const client = new DirectOscuClient({ consumerKey: 'key', consumerSecret: 'secret', appId: 'app', fetchImpl });
    await assert.rejects(
      client.invoke('save-item', { itemCd: 'item-1' }, { tin: 'P1', bhfId: '00', cmcKey: 'ctx' }, { confirmMutation: true }),
      error => error.code === 'oscu_outcome_unknown' && error.outcomeUnknown === true,
    );
  }
});


test('normal network transport is rejected', () => {
  assert.throws(() => new DirectOscuClient({consumerKey:'fixture',consumerSecret:'fixture',appId:'fixture'}), /synthetic/);
  assert.throws(() => new DirectOscuClient({consumerKey:'fixture',consumerSecret:'fixture',appId:'fixture',fetchImpl:globalThis.fetch}), /synthetic/);
});

import { readFileSync } from 'node:fs';
const phase4 = JSON.parse(readFileSync(new URL('../../../contracts/fixtures/phase4-oscu-examples.json', import.meta.url), 'utf8'));
const context = { tin: 'fixture-value', bhfId: 'fixture-value', cmcKey: 'fixture-context' };
for (const entry of phase4.operations) {
  test('Phase4 example wire: ' + entry.id, async () => {
    const calls = [];
    const fetchImpl = async (input, init) => {
      const url = String(input);
      calls.push(url);
      const headers = new Headers(init.headers);
      if (url.includes('/v1/token/generate')) {
        assert.equal(init.method, 'GET');
        assert.equal(url, 'https://sbx.kra.go.ke/v1/token/generate?grant_type=client_credentials');
        assert.match(headers.get('authorization'), /^Basic /);
        return Response.json({ access_token: 'fixture-token' });
      }
      assert.equal(url, phase4.base_url + entry.path);
      assert.equal(init.method, entry.method);
      assert.deepEqual(JSON.parse(init.body), entry.payload);
      assert.equal(headers.get('authorization'), 'Bearer fixture-token');
      assert.equal(headers.get('apigee_app_id'), 'fixture-app');
      for (const [name, value] of Object.entries(context)) {
        assert.equal(headers.get(name), entry.headers.includes(name) ? value : null);
      }
      return Response.json({ fixture: true });
    };
    const sdk = new DirectOscuClient({ consumerKey: 'fixture-key', consumerSecret: 'fixture-secret', appId: 'fixture-app', fetchImpl });
    if (entry.mutates) {
      await assert.rejects(sdk.invoke(entry.id, entry.payload, context), /confirmation/);
      assert.equal(calls.length, 0);
    }
    assert.deepEqual(await sdk.invoke(entry.id, entry.payload, context, { confirmMutation: entry.mutates }), { fixture: true });
    assert.equal(calls.length, 2);
  });
  if (entry.mutates) {
    for (const [status, body] of [[401, '{}'], [429, '{}'], [503, '{}'], [200, 'not-json'], [200, ''], [200,'x'.repeat(65537)]]) {
      test('Phase4 mutation uncertainty: ' + entry.id + ' ' + status + ' ' + body.length, async () => {
        let dispatches = 0;
        const fetchImpl = async input => {
          if (String(input).includes('/v1/token/generate')) return Response.json({ access_token: 'fixture-token' });
          dispatches++;
          return new Response(body, { status });
        };
        const sdk = new DirectOscuClient({ consumerKey: 'fixture-key', consumerSecret: 'fixture-secret', appId: 'fixture-app', fetchImpl });
        await assert.rejects(sdk.invoke(entry.id, entry.payload, context, {confirmMutation:true}), e => e.code === 'oscu_outcome_unknown' && e.outcomeUnknown === true);
        assert.equal(dispatches, 1);
      });
    }
  }
}
