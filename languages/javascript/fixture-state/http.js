/** Explicit test-only HTTP launcher; never included in API image or normal startup. */
import { createHmac, randomBytes } from "node:crypto";
import { StateFixtureDriver } from "./driver.js";
const HEX = /^[0-9a-f]{64}$/;
const matches = (pattern, text) => typeof text === "string" && pattern.exec(text)?.[0] === text;
const RAW_KEY = /^fixture-key-[0-9a-f]{64}$/;
const FIXTURE_VALUE = /^fixture-[a-z0-9-]{1,64}$/;
const IDEM = /^[A-Za-z0-9._:-]{16,128}$/;
const MAX = 8192;
const READ = "pin-checker-by-pin", WRITE = "nil-return-filing";
function port(env, name) {
    const text = env[name];
    if (!matches(/^[1-9][0-9]{0,4}$/, text) || Number(text) > 65535)
        throw Error("invalid");
    return Number(text);
}
function object(value) {
    return typeof value === "object" && value !== null && !Array.isArray(value);
}
function exact(value, keys) {
    return Object.keys(value).length === keys.length && keys.every(k => Object.hasOwn(value, k));
}
// Only flat payload objects of strings and boolean consent are supported;
// scan the JSON grammar and compare decoded key names rather than letting
// JSON.parse silently overwrite duplicate member names.
function parse(raw) {
    const text = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(raw);
    const quote = /"(?:[^"\\\u0000-\u001f]|\\(?:["\\/bfnrt]|u[\da-fA-F]{4}))*"/y;
    let pos = 0;
    const fail = () => { throw Error("invalid"); };
    const ws = () => { while (pos < text.length && /[ \t\r\n]/.test(text[pos]))
        pos++; };
    const take = (c) => { if (text[pos] !== c)
        fail(); pos++; };
    const word = () => {
        quote.lastIndex = pos;
        const token = quote.exec(text);
        if (!token)
            return fail();
        pos = quote.lastIndex;
        return JSON.parse(token[0]);
    };
    const value = (level) => {
        if (level > 2)
            return fail();
        ws();
        if (text[pos] === '"')
            return word();
        if (text.startsWith("true", pos)) {
            pos += 4;
            return true;
        }
        if (text.startsWith("false", pos)) {
            pos += 5;
            return false;
        }
        if (text.startsWith("null", pos)) {
            pos += 4;
            return null;
        }
        if (text[pos] !== "{")
            return fail();
        take("{");
        ws();
        const out = Object.create(null);
        if (text[pos] !== "}")
            while (true) {
                const k = word();
                if (Object.hasOwn(out, k))
                    return fail();
                ws();
                take(":");
                out[k] = value(level + 1);
                ws();
                if (text[pos] === "}")
                    break;
                take(",");
                ws();
            }
        take("}");
        return out;
    };
    const out = value(0);
    ws();
    if (pos !== text.length || !object(out))
        return fail();
    return out;
}
function singleHeader(req, name) {
    const values = [];
    for (let i = 0; i < req.rawHeaders.length; i += 2)
        if (req.rawHeaders[i].toLowerCase() === name)
            values.push(req.rawHeaders[i + 1]);
    return values.length === 1 ? values[0] : undefined;
}
function send(res, status, body) {
    res.writeHead(status, { "content-type": "application/json", "cache-control": "no-store",
        "x-content-type-options": "nosniff", ...(status === 429 ? { "retry-after": "60" } : {}) });
    res.end(JSON.stringify(body));
}
const err = (res, status, error) => send(res, status, { error });
const ok = (res, status) => send(res, 200, { status, mock: true });
async function main() {
    if (process.env.KRA_PHASE3_HTTP !== "1")
        throw Error("invalid");
    const driver = new StateFixtureDriver(process.env);
    const httpPort = port(process.env, "KRA_PHASE3_HTTP_PORT"), effectPort = port(process.env, "KRA_PHASE3_EFFECT_PORT");
    if (new Set([httpPort, effectPort, port(process.env, "KRA_PHASE3_PORT")]).size !== 3)
        throw Error("invalid");
    const key = process.env.KRA_PHASE3_HMAC_KEY, token = process.env.KRA_PHASE3_EFFECT_TOKEN;
    if (!matches(HEX, key) || !matches(HEX, token))
        throw Error("invalid");
    const secret = Buffer.from(key, "hex");
    const digest = (domain, ...parts) => createHmac("sha256", secret)
        .update(["kra-http-fixture-v1", domain, ...parts].join("\0"), "utf8").digest("hex");
    const effect = async (kind) => {
        try {
            const response = await fetch("http://127.0.0.1:" + effectPort + "/effect", {
                method: "POST", redirect: "error", signal: AbortSignal.timeout(4000),
                headers: { Authorization: "Bearer " + token, "Content-Type": "application/json" }, body: JSON.stringify({ kind })
            });
            await response.body?.cancel();
            return response.status === 204;
        }
        catch {
            return false;
        }
    };
    // Programmatic injection only. Use no upstream credentials or real KRA transport.
    process.env.KRA_ENVIRONMENT = "sandbox";
    process.env.KRA_MOCK = "true";
    process.env.PROXY_API_KEYS = "fixture-unusable";
    process.env.PROXY_API_KEY_SCOPES_JSON = "{}";
    // Compiled outDir is dist/fixture-state; JS source fixture uses ../src/server.js.
    const modulePath = import.meta.url.includes("/dist/fixture-state/") ? "../server.js" : "../src/server.js";
    const { createServer, loadConfig } = await import(modulePath);
    const handler = async (req, res, id) => {
        try {
            if (id !== READ && id !== WRITE) {
                req.resume();
                return err(res, 404, "not_found");
            }
            const rawKey = singleHeader(req, "x-api-key");
            if (!matches(RAW_KEY, rawKey)) {
                req.resume();
                return err(res, 401, "unauthenticated");
            }
            const contentType = singleHeader(req, "content-type");
            if (!contentType || contentType.split(";")[0].trim().toLowerCase() !== "application/json") {
                req.resume();
                return err(res, 422, "invalid");
            }
            let bytes = 0, oversized = false;
            const chunks = [];
            for await (const chunk of req) {
                bytes += chunk.length;
                if (bytes > MAX) {
                    oversized = true;
                    chunks.length = 0;
                }
                if (!oversized)
                    chunks.push(Buffer.from(chunk));
            }
            if (oversized)
                return err(res, 422, "invalid");
            let body;
            try {
                body = parse(Buffer.concat(chunks));
            }
            catch {
                return err(res, 422, "invalid");
            }
            if (body.consent !== true)
                return err(res, 400, "invalid");
            if (!exact(body, ["consent", "payload"]) || !object(body.payload))
                return err(res, 422, "invalid");
            const p = body.payload, fields = ["subject", "branch", "device", "purpose", "value"];
            if (!exact(p, fields) || !fields.every(k => matches(FIXTURE_VALUE, p[k])))
                return err(res, 422, "invalid");
            const [subject, branch, device, purpose, value] = fields.map(k => p[k]);
            const write = id === WRITE, idem = singleHeader(req, "idempotency-key");
            if (write && !matches(IDEM, idem))
                return err(res, 400, "invalid");
            const op = "kra:" + id;
            const dispatch = { action: "dispatch", credential: digest("credential", rawKey), operation: op,
                context: digest("context", subject, branch, device), purpose: digest("purpose", purpose),
                idem_key: write ? digest("idem", idem) : null,
                fingerprint: write ? digest("fingerprint", subject, branch, device, purpose, value) : null,
                ticket: write ? digest("ticket", randomBytes(32).toString("hex")) : null };
            const row = await driver.request(dispatch);
            if (!("decision" in row))
                return err(res, 503, "unavailable");
            switch (row.decision) {
                case "unauthenticated": return err(res, 401, "unauthenticated");
                case "denied": return err(res, 403, "denied");
                case "rate-limited": return err(res, 429, "rate_limited");
                case "conflict": return err(res, 409, "conflict");
                case "pending":
                case "unknown":
                case "reconciled-not-applied": return err(res, 409, "outcome_unresolved");
                case "invalid-idempotency": return err(res, 400, "invalid");
                case "completed":
                case "reconciled-applied": return write ? ok(res, "fixture_replayed") : err(res, 503, "unavailable");
                case "authorized": return !write && (await effect("read")) ? ok(res, "fixture_read") : err(res, 502, "outcome_unknown");
                case "reserved": break;
                default: return err(res, 503, "unavailable");
            }
            if (!write || !row.tenant)
                return err(res, 503, "unavailable");
            const sent = await effect("write"), state = sent && value !== "fixture-uncertain" ? "completed" : "unknown";
            const finished = await driver.request({ action: "finish", tenant: row.tenant, operation: op,
                idem_key: dispatch.idem_key, ticket: dispatch.ticket, state });
            if (!("finished" in finished) || finished.finished !== true)
                return err(res, 503, "unavailable");
            return state === "completed" ? ok(res, "fixture_completed") : err(res, 502, "outcome_unknown");
        }
        catch {
            if (!res.headersSent)
                return err(res, 503, "unavailable");
        }
    };
    const unavailable = async () => { throw Error("provider blocked"); };
    const server = createServer(loadConfig(process.env), unavailable, handler);
    server.listen(httpPort, "127.0.0.1");
}
main().catch(() => { process.exitCode = 2; });
