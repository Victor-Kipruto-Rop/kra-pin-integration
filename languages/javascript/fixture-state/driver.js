/** Native PostgreSQL state acceptance only; excluded from production builds. */
import { Client } from "pg";
import { pathToFileURL } from "node:url";
const MAX_LINE = 8192;
const HEX = /^[a-f0-9]{64}$/;
const OPS = /^(?:kra|oscu):[a-z0-9-]{1,96}$/;
const NULL_DECISIONS = new Set(["unauthenticated", "denied", "invalid-idempotency", "rate-limited"]);
const TENANT_DECISIONS = new Set([
    "authorized", "reserved", "pending", "completed", "unknown", "conflict",
    "reconciled-applied", "reconciled-not-applied"
]);
const invalid = () => { throw new Error("invalid"); };
const digest = (v) => typeof v === "string" && HEX.test(v) && v.length === 64;
const exact = (value, keys) => Object.keys(value).length === keys.length && keys.every(k => Object.hasOwn(value, k));
export function parseLine(raw) {
    if (raw.length === 0 || raw.length > MAX_LINE)
        return invalid();
    const text = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(raw);
    // All contract fields are flat strings or null. Decode JSON string tokens
    // individually; JSON.parse on an entire object would silently overwrite duplicates.
    const quoted = /"(?:[^"\\\u0000-\u001f]|\\(?:["\\/bfnrt]|u[\da-fA-F]{4}))*"/y;
    let pos = 0;
    const ws = () => { while (pos < text.length && /[ \t\r\n]/.test(text[pos]))
        pos++; };
    const take = (c) => { if (text[pos] !== c)
        invalid(); pos++; };
    const readString = () => {
        quoted.lastIndex = pos;
        const m = quoted.exec(text);
        if (!m)
            return invalid();
        pos = quoted.lastIndex;
        const result = JSON.parse(m[0]);
        return typeof result === "string" ? result : invalid();
    };
    const result = Object.create(null);
    ws();
    take("{");
    ws();
    if (text[pos] !== "}") {
        while (true) {
            const key = readString();
            if (Object.hasOwn(result, key))
                return invalid();
            ws();
            take(":");
            ws();
            if (text.startsWith("null", pos)) {
                result[key] = null;
                pos += 4;
            }
            else
                result[key] = readString();
            ws();
            if (text[pos] === "}")
                break;
            take(",");
            ws();
        }
    }
    take("}");
    ws();
    if (pos !== text.length)
        return invalid();
    return validate(result);
}
function validate(v) {
    if (typeof v.operation !== "string" || OPS.exec(v.operation)?.[0] !== v.operation)
        return invalid();
    if (v.action === "dispatch" &&
        exact(v, ["action", "credential", "operation", "context", "purpose", "idem_key", "fingerprint", "ticket"])) {
        if (!["credential", "context", "purpose"].every(k => digest(v[k])))
            return invalid();
        const triad = ["idem_key", "fingerprint", "ticket"].map(k => v[k]);
        if (!(triad.every(v => v === null) || triad.every(digest)))
            return invalid();
        return v;
    }
    if (v.action === "finish" &&
        exact(v, ["action", "tenant", "operation", "idem_key", "ticket", "state"])) {
        if (!["tenant", "idem_key", "ticket"].every(k => digest(v[k])))
            return invalid();
        if (v.state !== "completed" && v.state !== "unknown")
            return invalid();
        return v;
    }
    return invalid();
}
export class StateFixtureDriver {
    port;
    password;
    constructor(env) {
        if (Object.keys(env).some(k => k.startsWith("PG")) || env.KRA_PHASE3_FIXTURE !== "1" ||
            env.KRA_PHASE3_HOST !== "127.0.0.1" || env.KRA_PHASE3_DATABASE !== "kra_phase3_fixture" ||
            env.KRA_PHASE3_USER !== "fixture_dispatch_login")
            invalid();
        const port = env.KRA_PHASE3_PORT ?? "";
        const password = env.KRA_PHASE3_PASSWORD ?? "";
        if (/^[1-9][0-9]{0,4}$/.exec(port)?.[0] !== port || Number(port) > 65535 ||
            Buffer.byteLength(password) === 0 || Buffer.byteLength(password) > 4096 || password.includes("\0"))
            invalid();
        this.port = Number(port);
        this.password = password;
    }
    async request(input) {
        const v = validate(input);
        const conn = new Client({
            host: "127.0.0.1", port: this.port, database: "kra_phase3_fixture",
            user: "fixture_dispatch_login", password: this.password, ssl: false,
            connectionTimeoutMillis: 3000, statement_timeout: 5000, query_timeout: 6000,
            options: "-c lock_timeout=3000", application_name: "kra-phase3-node-fixture",
        });
        try {
            await conn.connect();
            await conn.query("BEGIN");
            const identity = await conn.query("SELECT host(inet_server_addr()) AS host,inet_server_port() AS port,current_database() AS db,current_user AS usr");
            const i = identity.rows[0];
            if (identity.rows.length !== 1 || i.host !== "127.0.0.1" || i.port !== this.port ||
                i.db !== "kra_phase3_fixture" || i.usr !== "fixture_dispatch_login")
                throw Error("unavailable");
            let out;
            if (v.action === "dispatch") {
                const r = await conn.query("SELECT decision,tenant FROM kra_fixture.dispatch($1::kra_fixture.digest,$2::kra_fixture.operation," +
                    "$3::kra_fixture.digest,$4::kra_fixture.digest,$5::kra_fixture.digest,$6::kra_fixture.digest,$7::kra_fixture.digest)", [v.credential, v.operation, v.context, v.purpose, v.idem_key, v.fingerprint, v.ticket]);
                const row = r.rows[0];
                if (r.rows.length !== 1 ||
                    !(NULL_DECISIONS.has(row.decision) && row.tenant === null ||
                        TENANT_DECISIONS.has(row.decision) && digest(row.tenant)))
                    throw Error("unavailable");
                out = { decision: row.decision, tenant: row.tenant };
            }
            else {
                const r = await conn.query("SELECT kra_fixture.finish($1::kra_fixture.digest,$2::kra_fixture.operation," +
                    "$3::kra_fixture.digest,$4::kra_fixture.digest,$5::text) AS finished", [v.tenant, v.operation, v.idem_key, v.ticket, v.state]);
                if (r.rows.length !== 1 || typeof r.rows[0].finished !== "boolean")
                    throw Error("unavailable");
                out = { finished: r.rows[0].finished };
            }
            await conn.query("COMMIT");
            return out;
        }
        catch {
            // Closing an uncommitted connection rolls back. Never retry an uncertain commit.
            return { error: "unavailable" };
        }
        finally {
            try {
                await conn.end();
            }
            catch { /* already closed; no retry */ }
        }
    }
}
function write(value) {
    return new Promise((resolve, reject) => process.stdout.write(JSON.stringify(value) + "\n", error => error ? reject(error) : resolve()));
}
async function main() {
    let driver;
    try {
        driver = new StateFixtureDriver(process.env);
    }
    catch {
        await write({ error: "invalid" });
        process.exitCode = 2;
        return;
    }
    let line = Buffer.alloc(0), discard = false;
    const respond = async (raw) => {
        let req;
        try {
            req = parseLine(raw);
        }
        catch {
            await write({ error: "invalid" });
            return;
        }
        await write(await driver.request(req));
    };
    for await (const chunkValue of process.stdin) {
        const chunk = Buffer.isBuffer(chunkValue) ? chunkValue : Buffer.from(chunkValue);
        let start = 0;
        for (let i = 0; i < chunk.length; i++) {
            if (chunk[i] !== 10)
                continue;
            if (discard || line.length + i - start > MAX_LINE)
                await write({ error: "invalid" });
            else
                await respond(Buffer.concat([line, chunk.subarray(start, i)]));
            line = Buffer.alloc(0);
            discard = false;
            start = i + 1;
        }
        if (!discard) {
            if (line.length + chunk.length - start > MAX_LINE) {
                discard = true;
                line = Buffer.alloc(0);
            }
            else
                line = Buffer.concat([line, chunk.subarray(start)]);
        }
    }
    if (discard || line.length)
        await write({ error: "invalid" });
}
if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
    main().catch(() => { process.exitCode = 1; });
}
