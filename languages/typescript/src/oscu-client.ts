import { readFileSync } from 'node:fs';
import { Buffer } from 'node:buffer';

const TOKEN_URL = 'https://sbx.kra.go.ke/v1/token/generate?grant_type=client_credentials';
const API_BASE = 'https://sbx.kra.go.ke/etims-oscu/api/v1';

type Operation = { id: string; method: string; path: string; headers: string[]; mutates: boolean };
type Manifest = { operations: Operation[] };
const manifest = JSON.parse(readFileSync(new URL('./etims_oscu_endpoints.json', import.meta.url), 'utf8')) as Manifest;

type RecordValue = Record<string, unknown>;
const DEPTH = 32;
const LIMIT = 65_536;
const object = (value: unknown): value is RecordValue =>
  typeof value === "object" && value !== null && !Array.isArray(value);
const fail = (): never => { throw new Error("Invalid synthetic JSON"); };

// Strict duplicate-key detection before native JSON.parse, including escaped
// aliases, bounded nesting and UTF-8. Token validation is fixture-specific.
function parseFixture(raw: Uint8Array, cap = LIMIT, tokenRules = false): RecordValue {
  if (!raw.length || raw.length > cap) fail();
  const source = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(raw);
  let pos = 0;
  const space = () => {
    while (pos < source.length && /[ \t\r\n]/.test(source[pos])) pos++;
  };
  const take = (char: string) => {
    if (source[pos] !== char) fail();
    pos++;
  };
  const quoted = (): string => {
    const start = pos;
    take('"');
    while (pos < source.length) {
      const char = source[pos++];
      if (char === '"' ) {
        const value: unknown = JSON.parse(source.slice(start, pos));
        if (typeof value !== "string") return fail();
        return value;
      }
      if (char === "\\") {
        if (pos >= source.length) fail();
        pos++;
      }
    }
    return fail();
  };
  const number = /-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?/y;
  const value = (depth: number): void => {
    if (depth > DEPTH) fail();
    space();
    switch (source[pos]) {
      case "{": {
        pos++;
        space();
        if (source[pos] === "}") { pos++; return; }
        const keys = new Set<string>();
        while (true) {
          const key = quoted();
          if (keys.has(key)) fail();
          keys.add(key);
          space();
          take(":");
          const start = pos;
          value(depth + 1);
          if (tokenRules && depth === 0 && key === "expires_in") {
            const lexeme = source.slice(start, pos).trim();
            if (!lexeme.startsWith('"') && !/^[1-9][0-9]{0,4}$(?![\s\S])/.test(lexeme)) fail();
          }
          space();
          if (source[pos] === "}") { pos++; return; }
          take(",");
          space();
        }
      }
      case "[": {
        pos++;
        space();
        if (source[pos] === "]") { pos++; return; }
        while (true) {
          value(depth + 1);
          space();
          if (source[pos] === "]") { pos++; return; }
          take(",");
        }
      }
      case '"': quoted(); return;
      default:
        for (const literal of ["true", "false", "null"]) {
          if (source.startsWith(literal, pos)) { pos += literal.length; return; }
        }
        number.lastIndex = pos;
        if (!number.exec(source)) fail();
        pos = number.lastIndex;
    }
  };
  value(0);
  space();
  if (pos !== source.length) fail();
  const parsed: unknown = JSON.parse(source);
  if (!object(parsed)) return fail();
  return parsed;
}

export class OscuError extends Error {
  constructor(
    public readonly code: string,
    message: string,
    public readonly outcomeUnknown = false,
  ) {
    super(message);
    this.name = 'OscuError';
  }
}

export type OscuClientOptions = {
  consumerKey: string;
  consumerSecret: string;
  appId: string;
  fetchImpl?: typeof fetch;
  timeoutMs?: number;
};

export type TenantContext = { tin?: string; bhfId?: string; cmcKey?: string };

/** Server-side only KRA direct OSCU sandbox client. */
export class DirectOscuClient {
  private readonly operations = new Map(manifest.operations.map(operation => [operation.id, operation]));
  private readonly fetchImpl: typeof fetch;
  private readonly timeoutMs: number;
  private accessToken?: { value: string; expiresAt: number };
  private refresh?: Promise<{ value: string; expiresAt: number }>;

  constructor(private readonly options: OscuClientOptions) {
    if (!options.consumerKey || !options.consumerSecret || !options.appId) {
      throw new TypeError('OSCU consumer credentials and app ID are required');
    }
    if (!options.fetchImpl || options.fetchImpl === globalThis.fetch) throw new TypeError('Explicit synthetic OSCU transport required');
    this.fetchImpl = options.fetchImpl;
    this.timeoutMs = options.timeoutMs ?? 20_000;
  }

  operationCount(): number { return this.operations.size; }

  private async getAccessToken(): Promise<{ value: string; expiresAt: number }> {
    if (this.accessToken && performance.now() < this.accessToken.expiresAt - 60_000) return this.accessToken;
    if (this.refresh) return this.refresh;
    this.accessToken = undefined;
    const issue = async () => {
      try {
        const basic = Buffer.from(`${this.options.consumerKey}:${this.options.consumerSecret}`).toString('base64');
        const issuedAt = performance.now();
        const response = await this.fetchImpl(TOKEN_URL, {
          method: 'GET',
          headers: { Authorization: `Basic ${basic}`, Accept: 'application/json' },
          signal: AbortSignal.timeout(this.timeoutMs), redirect: 'error',
        });
        if (response.status !== 200) throw new Error('token request rejected');
        const input = new Uint8Array(await response.arrayBuffer());
        const body = parseFixture(input, 16_384, true);
        const token = body.access_token;
        const ttl = typeof body.expires_in === 'string' && /^[1-9][0-9]{0,4}$(?![\s\S])/.test(body.expires_in)
          ? Number(body.expires_in) : body.expires_in;
        if (typeof token !== 'string' || token.length > 4096 || !/^[A-Za-z0-9._~+/\-]+=*$(?![\s\S])/.test(token)
          || typeof ttl !== 'number' || !Number.isInteger(ttl) || ttl < 1 || ttl > 86_400) {
          throw new Error('invalid synthetic token response');
        }
        const issued = { value: token, expiresAt: issuedAt + ttl * 1000 };
        if (issued.expiresAt <= performance.now()) throw new Error("synthetic token expired before use");
        this.accessToken = issued;
        return issued;
      } catch {
        throw new OscuError('oscu_auth_failed', 'Could not obtain a valid synthetic OSCU access token');
      }
    };
    const pending = issue();
    this.refresh = pending;
    try { return await pending; }
    finally { if (this.refresh === pending) this.refresh = undefined; }
  }

  async invoke(
    operationId: string,
    payload: Record<string, unknown>,
    tenantContext: TenantContext = {},
    options: { confirmMutation?: boolean } = {},
  ): Promise<unknown> {
    const operation = this.operations.get(operationId);
    if (!operation) throw new TypeError('Unknown OSCU operation ID');
    if (!payload || typeof payload !== 'object' || Array.isArray(payload)) throw new TypeError('payload must be a JSON object');
    if (operation.mutates && options.confirmMutation !== true) {
      throw new TypeError('Operation may mutate KRA state; explicit confirmation required');
    }
    const headers: Record<string, string> = {
      apigee_app_id: this.options.appId,
      Accept: 'application/json',
      'Content-Type': 'application/json',
    };
    for (const name of operation.headers) {
      if (name === 'apigee_app_id') continue;
      const value = tenantContext[name as keyof TenantContext];
      if (!value) throw new TypeError(`Missing required OSCU context: ${name}`);
      headers[name] = value;
    }
    const issued = await this.getAccessToken();
    headers.Authorization = `Bearer ${issued.value}`;
    let response: Response;
    try {
      response = await this.fetchImpl(`${API_BASE}${operation.path}`, {
        method: 'POST',
        headers,
        body: JSON.stringify(payload),
        signal: AbortSignal.timeout(this.timeoutMs), redirect: 'error',
      });
    } catch {
      throw new OscuError(
        operation.mutates ? 'oscu_outcome_unknown' : 'oscu_upstream_unreachable',
        operation.mutates ? 'KRA OSCU request outcome is unknown; reconcile before resubmitting' : 'Could not reach KRA OSCU',
        operation.mutates,
      );
    }
    if (response.status === 401 && this.accessToken === issued) this.accessToken = undefined;
    if (!response.ok) {
      if (operation.mutates) {
        throw new OscuError('oscu_outcome_unknown', 'Unconfirmed OSCU outcome; reconcile before resubmitting', true);
      }
      throw new OscuError('oscu_request_rejected', `KRA OSCU rejected request (HTTP ${response.status})`);
    }
    let raw: Uint8Array;
    try { raw = new Uint8Array(await response.arrayBuffer()); }
    catch {
      if (operation.mutates) throw new OscuError('oscu_outcome_unknown', 'KRA OSCU response could not be read; reconcile before resubmitting', true);
      throw new OscuError('oscu_response_read_failed', 'Could not read KRA OSCU response');
    }
    if (raw.length > 65536 || !raw.length) {
      if (operation.mutates) throw new OscuError('oscu_outcome_unknown', 'Unconfirmed OSCU response; reconcile before resubmitting', true);
      throw new OscuError('oscu_invalid_response', 'Invalid OSCU response');
    }
    try { return parseFixture(raw); }
    catch {
      if (operation.mutates) throw new OscuError('oscu_outcome_unknown', 'KRA OSCU returned an invalid response; reconcile before resubmitting', true);
      throw new OscuError('oscu_invalid_response', 'KRA OSCU returned a non-JSON response');
    }
  }
}
