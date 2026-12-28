import http from 'node:http';
import { createHash, timingSafeEqual } from 'node:crypto';
import { pathToFileURL } from 'node:url';
export const services = Object.freeze({
    'authorization': false, 'pin-checker-by-pin': false, 'pin-checker-by-id': false,
    'fetch-taxpayer-obligations': false, 'know-kra-tax-service-office': false,
    'tax-compliance-certificate-application': true, 'tax-compliance-certificate-checker': false,
    'vat-exemption-checker': false, 'it-exemption-checker': false, 'nil-return-filing': true,
    'tot-return-filing': true, 'income-tax-withholding-prn-generation': true,
    'vat-withholding-prn-generation': true, 'rental-withholding-prn-generation': true,
    'excise-license-checker-by-pin': false, 'excise-license-checker-by-certificate-number': false,
    'customs-declaration-status-checker': false, 'customs-tax-calculator': false,
    'import-certificate-checker-by-pin': false, 'import-certificate-checker-by-cert-number': false,
    'invoice-checker': false, 'etims-oscu-integrator-automated-testing': true,
});
const MAX_BODY = 65_536;
const MAX_TOKEN = 16_384;
const digest = (key) => createHash('sha256').update(key).digest('hex');
const object = (value) => typeof value === 'object' && value !== null && !Array.isArray(value);
export function loadConfig(env) {
    if ((env.KRA_ENVIRONMENT ?? 'sandbox') !== 'sandbox')
        throw Error('Only sandbox mode is available until release approval');
    const mode = env.KRA_MOCK ?? 'true';
    if (mode !== 'true' && mode !== 'false')
        throw Error('Invalid KRA_MOCK');
    const mock = mode === 'true';
    if ((env.REQUIRE_CONSENT ?? 'true') !== 'true')
        throw Error('Consent is mandatory');
    const keys = (env.PROXY_API_KEYS ?? '').split(',').map(s => s.trim()).filter(Boolean);
    if (!keys.length || new Set(keys).size !== keys.length || (!mock && keys.some(k => Buffer.byteLength(k) < 32))) {
        throw Error('Valid unique proxy keys are required; live keys need at least 32 bytes');
    }
    const consumerKey = env.KRA_PIN_CONSUMER_KEY ?? '', consumerSecret = env.KRA_PIN_CONSUMER_SECRET ?? '';
    if (!mock && (!consumerKey || !consumerSecret))
        throw Error('Sandbox consumer credentials are required');
    const raw = JSON.parse(env.PROXY_API_KEY_SCOPES_JSON ?? '{}');
    if (!object(raw))
        throw Error('Scope map must be an object');
    const known = new Set(keys.map(digest));
    const scopes = new Map();
    for (const [identity, ids] of Object.entries(raw)) {
        if (!known.has(identity) || !Array.isArray(ids) || ids.some(id => typeof id !== 'string' || !Object.hasOwn(services, id)) || new Set(ids).size !== ids.length) {
            throw Error('Invalid scope map');
        }
        scopes.set(identity, new Set(ids));
    }
    if (!mock && scopes.size !== known.size)
        throw Error('Every live key requires explicit scopes');
    return { mock, keys, scopes, consumerKey, consumerSecret };
}
class RequestError extends Error {
    status;
    constructor(status, message) {
        super(message);
        this.status = status;
    }
}
function send(res, status, data) {
    res.writeHead(status, { 'content-type': 'application/json', 'cache-control': 'no-store',
        'x-content-type-options': 'nosniff', ...(status === 429 ? { 'retry-after': '60' } : {}) });
    res.end(JSON.stringify(data));
}
function read(req) {
    return new Promise((resolve, reject) => {
        const media = req.headers['content-type'];
        if (typeof media !== 'string' || media.split(';')[0].trim().toLowerCase() !== 'application/json') {
            req.resume();
            reject(new RequestError(415, 'JSON content type required'));
            return;
        }
        const chunks = [];
        let size = 0;
        let rejected = false;
        req.on('data', (chunk) => {
            if (rejected)
                return;
            size += chunk.length;
            if (size > MAX_BODY) {
                rejected = true;
                chunks.length = 0;
                reject(new RequestError(413, 'Request too large'));
            }
            else
                chunks.push(chunk);
        });
        req.on('error', () => reject(new RequestError(400, 'Request interrupted')));
        req.on('end', () => {
            if (rejected)
                return;
            try {
                const result = JSON.parse(Buffer.concat(chunks).toString('utf8'));
                if (!object(result))
                    throw Error('Expected JSON object');
                resolve(result);
            }
            catch {
                reject(new RequestError(422, 'Invalid JSON object'));
            }
        });
    });
}
function validPayload(id, payload) {
    const names = Object.keys(payload);
    if (id === 'authorization')
        return names.length === 0;
    if (id === 'fetch-taxpayer-obligations')
        return names.length === 1 && typeof payload.taxPayerPin === 'string' && /^[A-Za-z0-9]{1,20}$/.test(payload.taxPayerPin);
    if (id === 'vat-exemption-checker')
        return names.length === 1 && typeof payload.VatExemptionCertificateNo === 'string' && !!payload.VatExemptionCertificateNo.trim();
    return true;
}
function mockLookup(byId, value) {
    const found = byId ? value === '00000000' : value === 'A000000000B';
    return { found, pin: found ? 'A000000000B' : null, taxpayer_name: found ? 'DEMO T*****' : null,
        environment: 'sandbox', mock: true, raw: null };
}
async function boundedToken(response) {
    if (!response.ok || !response.body)
        throw Error('Authorization rejected');
    const reader = response.body.getReader();
    const chunks = [];
    let size = 0;
    try {
        while (true) {
            const next = await reader.read();
            if (next.done)
                break;
            size += next.value.length;
            if (size > MAX_TOKEN)
                throw Error('Token response too large');
            chunks.push(next.value);
        }
    }
    finally {
        await reader.cancel();
    }
    const data = JSON.parse(Buffer.concat(chunks).toString('utf8'));
    if (!object(data) || typeof data.access_token !== 'string' || !data.access_token || data.access_token.length > 8192)
        throw Error('Invalid token');
    const ttl = Number(data.expires_in ?? 3600);
    if (!Number.isFinite(ttl) || ttl <= 0)
        throw Error('Invalid expiry');
    return { value: data.access_token, expires: Date.now() + Math.min(ttl, 3600) * 1000 };
}
export function createServer(config, transport = fetch, fixtureCatalog) {
    if (fixtureCatalog && !config.mock)
        throw Error('Fixture catalog requires mock configuration');
    const hits = new Map();
    let token;
    let pending;
    async function authorizeUpstream() {
        if (token && token.expires > Date.now() + 60_000)
            return;
        pending ??= transport('https://sbx.kra.go.ke/v1/token/generate?grant_type=client_credentials', {
            headers: { authorization: 'Basic ' + Buffer.from(`${config.consumerKey}:${config.consumerSecret}`).toString('base64') },
            redirect: 'error', signal: AbortSignal.timeout(15_000),
        }).then(boundedToken);
        try {
            token = await pending;
        }
        finally {
            pending = undefined;
        }
    }
    function authorize(identity, service) {
        if ((!config.mock || config.scopes.size) && !config.scopes.get(identity)?.has(service)) {
            throw new RequestError(403, 'Proxy key not authorized for this service');
        }
    }
    const server = http.createServer(async (req, res) => {
        try {
            // The normal app never supplies this programmatic test-only hook from environment.
            if (fixtureCatalog) {
                const path = req.url ?? '';
                if (req.method !== 'POST' || !path.startsWith('/v1/kra/'))
                    return send(res, 404, { error: 'not_found' });
                await fixtureCatalog(req, res, path.slice('/v1/kra/'.length));
                return;
            }
            if (req.method === 'GET' && req.url === '/health')
                return send(res, 200, { status: 'ok', environment: 'sandbox', mock: config.mock, services: Object.keys(services).length });
            const url = req.url ?? '';
            const catalog = url.startsWith('/v1/kra/'), byId = url === '/v1/pin/verify-by-id';
            if (req.method !== 'POST' || (!catalog && !byId && url !== '/v1/pin/verify'))
                throw new RequestError(404, 'Not found');
            const key = req.headers['x-api-key'];
            if (typeof key !== 'string' || !config.keys.some(k => Buffer.byteLength(k) === Buffer.byteLength(key) && timingSafeEqual(Buffer.from(k), Buffer.from(key))))
                throw new RequestError(401, 'Invalid or missing X-API-Key');
            const identity = digest(key), now = Date.now(), q = (hits.get(identity) ?? []).filter(t => now - t < 60_000);
            if (q.length >= 30)
                throw new RequestError(429, 'Rate limit exceeded');
            q.push(now);
            hits.set(identity, q);
            const id = catalog ? url.slice('/v1/kra/'.length) : byId ? 'pin-checker-by-id' : 'pin-checker-by-pin';
            if (!Object.hasOwn(services, id))
                throw new RequestError(404, 'Unknown KRA service');
            authorize(identity, id);
            const body = await read(req);
            if (body.consent !== true)
                throw new RequestError(400, 'consent must be true');
            if (catalog) {
                if (!object(body.payload) || Object.keys(body).some(k => k !== 'consent' && k !== 'payload'))
                    throw new RequestError(422, 'Expected consent and object payload');
                const idem = req.headers['idempotency-key'];
                if (services[id] && (typeof idem !== 'string' || !/^[A-Za-z0-9._:-]{16,128}$/.test(idem)))
                    throw new RequestError(400, 'Valid Idempotency-Key required');
                if (!validPayload(id, body.payload))
                    throw new RequestError(422, 'Invalid documented payload shape');
                if (config.mock || id !== 'authorization')
                    throw new RequestError(501, 'Verified upstream contract and subject authority required; live writes unavailable');
                await authorizeUpstream();
                return send(res, 200, { authorized: true, token_type: 'Bearer' });
            }
            if (!config.mock)
                throw new RequestError(501, 'Live taxpayer access requires verified contract and subject authority');
            const value = byId ? body.taxpayer_id : body.pin;
            const allowed = byId ? ['taxpayer_id', 'taxpayer_type', 'consent'] : ['pin', 'consent'];
            if (Object.keys(body).some(k => !allowed.includes(k)) || typeof value !== 'string')
                throw new RequestError(422, 'Invalid identifier');
            const normalized = value.trim().toUpperCase();
            const type = body.taxpayer_type ?? 'KE';
            if (!(byId ? /^[A-Z0-9]{5,20}$/ : /^[A-Z0-9]{9,11}$/).test(normalized) || (byId && (typeof type !== 'string' || !/^[A-Za-z]{2}$/.test(type))))
                throw new RequestError(422, 'Invalid identifier');
            return send(res, 200, mockLookup(byId, normalized));
        }
        catch (error) {
            if (!res.headersSent)
                send(res, error instanceof RequestError ? error.status : 502, { detail: error instanceof RequestError ? error.message : 'KRA request failed' });
        }
    });
    server.requestTimeout = 20_000;
    server.headersTimeout = 10_000;
    server.maxHeadersCount = 50;
    return server;
}
export const server = createServer(loadConfig(process.env));
if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
    server.listen(Number(process.env.PORT ?? '8000'), () => console.log('KRA sandbox template listening'));
}
