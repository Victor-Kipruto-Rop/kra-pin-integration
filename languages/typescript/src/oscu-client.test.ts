import test from 'node:test';
import assert from 'node:assert/strict';
import { DirectOscuClient } from './oscu-client.js';

test('registry contains 23 OSCU operations', () => {
  const client = new DirectOscuClient({ consumerKey: 'key', consumerSecret: 'secret', appId: 'app', fetchImpl: async () => { throw new Error('network disabled'); } });
  assert.equal(client.operationCount(), 23);
});

test('unknown operation fails before network', async () => {
  let called = false;
  const client = new DirectOscuClient({ consumerKey: 'key', consumerSecret: 'secret', appId: 'app', fetchImpl: async () => { called = true; throw new Error('network'); } });
  await assert.rejects(client.invoke('not-real', {}, {}), /Unknown OSCU/);
  assert.equal(called, false);
});

test('mutation requires explicit confirmation before network', async () => {
  let called = false;
  const client = new DirectOscuClient({ consumerKey: 'key', consumerSecret: 'secret', appId: 'app', fetchImpl: async () => { called = true; throw new Error('network'); } });
  await assert.rejects(client.invoke('save-item', {}, { tin: 'P1', bhfId: '00', cmcKey: 'x' }), /confirmation/);
  assert.equal(called, false);
});

test('read-only operation uses fixed sandbox URLs and bearer auth', async () => {
  const calls: Array<{ url: string; options: RequestInit }> = [];
  const fetchImpl: typeof fetch = async (input, init = {}) => {
    const url = String(input);
    calls.push({ url, options: init });
    if (url.includes('/v1/token/generate')) {
      return new Response(JSON.stringify({ access_token: 'token', expires_in: 3600 }), { status: 200 });
    }
    return new Response('{"ok":true}', { status: 200 });
  };
  const client = new DirectOscuClient({ consumerKey: 'key', consumerSecret: 'secret', appId: 'app', fetchImpl });
  assert.deepEqual(await client.invoke('branch-list', {}, { tin: 'P123', bhfId: '00', cmcKey: 'ctx' }), { ok: true });
  assert.equal(calls[0].url, 'https://sbx.kra.go.ke/v1/token/generate?grant_type=client_credentials');
  assert.equal(calls[1].url, 'https://sbx.kra.go.ke/etims-oscu/api/v1/branchList');
  assert.equal((calls[1].options.headers as Record<string, string>).Authorization, 'Bearer token');
});


test('mutating 5xx and malformed responses are marked as unknown outcomes', async () => {
  const responses = [
    new Response('{"error":"temporary"}', { status: 503 }),
    new Response('not-json', { status: 200 }),
    new Response('', { status: 200 }),
    new Response('{}', { status: 401 }),
    new Response('{}', { status: 429 }),
    new Response('x'.repeat(65537), {status:200}),
  ];
  for (const operationResponse of responses) {
    const fetchImpl: typeof fetch = async input => String(input).includes('/v1/token/generate')
      ? new Response(JSON.stringify({ access_token: 'token', expires_in: 3600 }), { status: 200 })
      : operationResponse;
    const client = new DirectOscuClient({ consumerKey: 'key', consumerSecret: 'secret', appId: 'app', fetchImpl });
    await assert.rejects(
      client.invoke('save-item', { itemCd: 'item-1' }, { tin: 'P1', bhfId: '00', cmcKey: 'ctx' }, { confirmMutation: true }),
      error => error instanceof Error && (error as Error & { code?: string; outcomeUnknown?: boolean }).code === 'oscu_outcome_unknown'
        && (error as Error & { outcomeUnknown?: boolean }).outcomeUnknown === true,
    );
  }
});


test('normal network transport is rejected', () => {
  assert.throws(() => new DirectOscuClient({consumerKey:'fixture',consumerSecret:'fixture',appId:'fixture'}), /synthetic/);
  assert.throws(() => new DirectOscuClient({consumerKey:'fixture',consumerSecret:'fixture',appId:'fixture',fetchImpl:globalThis.fetch}), /synthetic/);
});

import { readFileSync } from 'node:fs';
type Phase4Entry = { id: string; method: string; path: string; headers: string[]; mutates: boolean; payload: Record<string, unknown> };
const phase4: { base_url: string; operations: Phase4Entry[] } = JSON.parse(readFileSync(new URL('../../../contracts/fixtures/phase4-oscu-examples.json', import.meta.url), 'utf8'));
const context = { tin: 'fixture-value', bhfId: 'fixture-value', cmcKey: 'fixture-context' };
for (const entry of phase4.operations) {
  test('Phase4 example wire: ' + entry.id, async () => {
    const calls: string[] = [];
    const fetchImpl: typeof fetch = async (input, init = {}) => {
      const url = String(input);
      calls.push(url);
      const headers = new Headers(init.headers);
      if (url.includes('/v1/token/generate')) {
        assert.equal(init.method, 'GET');
        assert.equal(url, 'https://sbx.kra.go.ke/v1/token/generate?grant_type=client_credentials');
        assert.match(headers.get('authorization') ?? '', /^Basic /);
        return Response.json({ access_token: 'fixture-token', expires_in: 3600 });
      }
      assert.equal(url, phase4.base_url + entry.path);
      assert.equal(init.method, entry.method);
      assert.deepEqual(JSON.parse(String(init.body)), entry.payload);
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
    for (const [status, body] of [[401, '{}'], [429, '{}'], [503, '{}'], [200, 'not-json'], [200, ''], [200,'x'.repeat(65537)]] as [number, string][]) {
      test('Phase4 mutation uncertainty: ' + entry.id + ' ' + status + ' ' + body.length, async () => {
        let dispatches = 0;
        const fetchImpl: typeof fetch = async input => {
          if (String(input).includes('/v1/token/generate')) return Response.json({ access_token: 'fixture-token', expires_in: 3600 });
          dispatches++;
          return new Response(body, { status });
        };
        const sdk = new DirectOscuClient({ consumerKey: 'fixture-key', consumerSecret: 'fixture-secret', appId: 'fixture-app', fetchImpl });
        await assert.rejects(sdk.invoke(entry.id, entry.payload, context, {confirmMutation:true}), e => e instanceof Error && (e as Error & { code?: string; outcomeUnknown?: boolean }).code === 'oscu_outcome_unknown' && (e as Error & { outcomeUnknown?: boolean }).outcomeUnknown === true);
        assert.equal(dispatches, 1);
      });
    }
  }
}

const tokenVectors: { cases: {id:string; http_status:number; body:string; accepted:boolean}[] } =
  JSON.parse(readFileSync(new URL('../../../contracts/fixtures/phase5-oscu-token-vectors.json', import.meta.url), 'utf8'));
for (const vector of tokenVectors.cases) {
  test('Phase5 synthetic token ' + vector.id, async () => {
    const methods: (string|undefined)[] = [];
    const fetchImpl: typeof fetch = async (_input, init) => {
      methods.push(init?.method);
      if (init?.method === 'GET') return new Response(vector.body, {status:vector.http_status});
      return Response.json({fixture:true});
    };
    const sdk = new DirectOscuClient({consumerKey:'fixture-key',consumerSecret:'fixture-secret',appId:'fixture-app',fetchImpl});
    if (vector.accepted) {
      assert.deepEqual(await sdk.invoke('branch-list',{},context),{fixture:true});
      assert.deepEqual(methods,['GET','POST']);
    } else {
      await assert.rejects(sdk.invoke('save-item',{},context,{confirmMutation:true}),
        e => e instanceof Error && (e as Error & {code?:string}).code === 'oscu_auth_failed');
      assert.deepEqual(methods,['GET']);
    }
  });
}
test('Phase5 cache single-flight, 401 invalidation and short TTL refresh without retry', async () => {
  const calls: string[] = [];
  const tokens = [{access_token:'fixture-first',expires_in:3600},{access_token:'fixture-short',expires_in:'1'},{access_token:'fixture-last',expires_in:3600}];
  const fetchImpl: typeof fetch = async (input,init) => {
    if (init?.method === 'GET') {
      const item=tokens.shift();
      assert.ok(item);
      calls.push('GET:'+item.access_token);
      await new Promise(resolve=>setTimeout(resolve,5));
      return Response.json(item);
    }
    calls.push('POST:'+new Headers(init?.headers).get('authorization'));
    return String(input).endsWith('/saveItem') ? new Response('{}',{status:401}) : Response.json({fixture:true});
  };
  const sdk = new DirectOscuClient({consumerKey:'fixture-key',consumerSecret:'fixture-secret',appId:'fixture-app',fetchImpl});
  await Promise.all(Array.from({length:16},()=>sdk.invoke('branch-list',{},context)));
  assert.equal(calls.length,17);
  assert.equal(calls.filter(x=>x==='GET:fixture-first').length,1);
  await assert.rejects(sdk.invoke('save-item',{},context,{confirmMutation:true}), e=>e instanceof Error && (e as Error & {outcomeUnknown?:boolean}).outcomeUnknown===true);
  assert.equal(calls.length,18);
  await sdk.invoke('branch-list',{},context);
  await sdk.invoke('branch-list',{},context);
  assert.deepEqual(calls.slice(-4),['GET:fixture-short','POST:Bearer fixture-short','GET:fixture-last','POST:Bearer fixture-last']);
});
