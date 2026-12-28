// Offline documentation fixture review only. Not compiled into the API image.
import { readFileSync } from "node:fs";
import { deepStrictEqual, equal, notEqual, throws } from "node:assert/strict";
import { resolve } from "node:path";
const VERSION = "2026-12-28.fixture.1";
const LIMIT = 65536;
const DEPTH = 64;
const own = (value, key) => Object.hasOwn(value, key);
const object = (value) => typeof value === "object" && value !== null && !Array.isArray(value);
const fail = () => { throw new Error("Invalid offline fixture"); };
// JSON.parse alone overwrites duplicate keys. Scan the entire grammar first,
// comparing decoded member names within each object, including escaped aliases.
function parseFixture(raw, cap = LIMIT) {
    if (!raw.length || raw.length > cap)
        fail();
    const source = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(raw);
    let pos = 0;
    const space = () => {
        while (pos < source.length && /[ \t\r\n]/.test(source[pos]))
            pos++;
    };
    const take = (char) => {
        if (source[pos] !== char)
            fail();
        pos++;
    };
    const quoted = () => {
        const start = pos;
        take('"');
        while (pos < source.length) {
            const char = source[pos++];
            if (char === '"') {
                const value = JSON.parse(source.slice(start, pos));
                if (typeof value !== "string")
                    return fail();
                return value;
            }
            if (char === "\\") {
                if (pos >= source.length)
                    fail();
                pos++;
            }
        }
        return fail();
    };
    const number = /-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?/y;
    const value = (depth) => {
        if (depth > DEPTH)
            fail();
        space();
        switch (source[pos]) {
            case "{": {
                pos++;
                space();
                if (source[pos] === "}") {
                    pos++;
                    return;
                }
                const keys = new Set();
                while (true) {
                    const key = quoted();
                    if (keys.has(key))
                        fail();
                    keys.add(key);
                    space();
                    take(":");
                    value(depth + 1);
                    space();
                    if (source[pos] === "}") {
                        pos++;
                        return;
                    }
                    take(",");
                    space();
                }
            }
            case "[": {
                pos++;
                space();
                if (source[pos] === "]") {
                    pos++;
                    return;
                }
                while (true) {
                    value(depth + 1);
                    space();
                    if (source[pos] === "]") {
                        pos++;
                        return;
                    }
                    take(",");
                }
            }
            case '"':
                quoted();
                return;
            default:
                for (const literal of ["true", "false", "null"]) {
                    if (source.startsWith(literal, pos)) {
                        pos += literal.length;
                        return;
                    }
                }
                number.lastIndex = pos;
                if (!number.exec(source))
                    fail();
                pos = number.lastIndex;
        }
    };
    value(0);
    space();
    if (pos !== source.length)
        fail();
    const parsed = JSON.parse(source);
    if (!object(parsed))
        return fail();
    return parsed;
}
const keywords = {
    object: ["type", "properties", "required", "additionalProperties"],
    array: ["type", "items", "maxItems"],
    string: ["type", "minLength", "maxLength", "pattern", "enum", "const"],
};
const nonnegative = (v) => Number.isSafeInteger(v) && v >= 0;
function checkSchema(schema) {
    if (schema === false)
        return;
    if (!object(schema) || typeof schema.type !== "string" || !Object.hasOwn(keywords, schema.type))
        return fail();
    const kind = schema.type;
    const allowed = keywords[kind];
    if (Object.keys(schema).some(key => !allowed.includes(key)))
        fail();
    if (kind === "object") {
        if (schema.additionalProperties !== false || !object(schema.properties)
            || !Array.isArray(schema.required) || schema.required.some(key => typeof key !== "string" || !own(schema.properties, key)))
            return fail();
        if (new Set(schema.required).size !== schema.required.length)
            fail();
        for (const child of Object.values(schema.properties))
            checkSchema(child);
    }
    else if (kind === "array") {
        if (!nonnegative(schema.maxItems))
            fail();
        checkSchema(schema.items);
    }
    else {
        if ((own(schema, "minLength") && !nonnegative(schema.minLength))
            || (own(schema, "maxLength") && !nonnegative(schema.maxLength))
            || (nonnegative(schema.minLength) && nonnegative(schema.maxLength) && schema.minLength > schema.maxLength)
            || (own(schema, "enum") && (!Array.isArray(schema.enum) || !schema.enum.length ||
                schema.enum.some(v => typeof v !== "string")))
            || (own(schema, "const") && typeof schema.const !== "string"))
            fail();
        if (own(schema, "pattern")) {
            if (typeof schema.pattern !== "string")
                return fail();
            new RegExp(schema.pattern, "u");
        }
    }
}
function matches(value, schema) {
    if (schema === false)
        return false;
    switch (schema.type) {
        case "object":
            return object(value)
                && schema.required.every(key => own(value, key))
                && Object.entries(value).every(([key, v]) => own(schema.properties, key) && matches(v, schema.properties[key]));
        case "array":
            return Array.isArray(value) && value.length <= schema.maxItems && value.every(v => matches(v, schema.items));
        case "string": {
            if (typeof value !== "string" || !value.length)
                return false;
            const count = [...value].length;
            if (count < (schema.minLength ?? 0) || count > (schema.maxLength ?? LIMIT)
                || !/[^\p{White_Space}]/u.test(value) || /[\u0000-\u001f\u007f-\u009f\ud800-\udfff]/u.test(value))
                return false;
            if (schema.pattern !== undefined) {
                const result = new RegExp(schema.pattern, "u").exec(value);
                if (!result || result[0] !== value)
                    return false;
            }
            return (schema.enum === undefined || schema.enum.includes(value))
                && (schema.const === undefined || value === schema.const);
        }
    }
}
function registry() {
    const root = parseFixture(readFileSync(resolve("../../contracts/phase2-contract-review.json")), 262144);
    if (root.version !== VERSION || !Array.isArray(root.services))
        return fail();
    const result = new Map();
    const active = new Map([
        ["fetch-taxpayer-obligations", "obligation-list"],
        ["know-kra-tax-service-office", "station"],
        ["excise-license-checker-by-pin", "excise-list"],
    ]);
    for (const service of root.services) {
        if (!object(service) || typeof service.id !== "string" || result.has(service.id)
            || service.live_enabled !== false)
            return fail();
        if (service.review_status === "example_shape_testable") {
            if (active.get(service.id) !== service.projection)
                fail();
            checkSchema(service.request);
            checkSchema(service.response);
            if (own(service, "negative_response"))
                checkSchema(service.negative_response);
            active.delete(service.id);
        }
        else if (service.review_status !== "catalog_observed_only"
            && service.review_status !== "contradictory_public_examples")
            fail();
        result.set(service.id, service);
    }
    if (result.size !== 22 || active.size !== 0)
        fail();
    return result;
}
const fields = (value) => object(value) ? value : fail();
const list = (value) => Array.isArray(value) ? value.map(fields) : fail();
const asString = (value) => typeof value === "string" ? value : fail();
const unique = (data, key) => {
    if (new Set(data.map(item => item[key])).size !== data.length)
        fail();
};
function isoDate(input) {
    const m = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(input);
    if (!m)
        return fail();
    const d = Number(m[1]), month = Number(m[2]), y = Number(m[3]);
    const leap = y % 4 === 0 && (y % 100 !== 0 || y % 400 === 0);
    const days = [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
    if (y < 1 || month < 1 || month > 12 || d < 1 || d > days[month - 1])
        fail();
    return `${m[3]}-${m[2]}-${m[1]}`;
}
const outcome = (value) => ({ outcome: value, synthetic: true });
function project(services, id, request, status, response) {
    const service = services.get(id);
    if (!service || service.review_status !== "example_shape_testable")
        return outcome("contract_unreviewed");
    let req;
    try {
        req = parseFixture(request);
        if (!matches(req, service.request))
            fail();
    }
    catch {
        return outcome("invalid_request");
    }
    try {
        if (typeof status !== "number" || !Number.isInteger(status) || status !== 200)
            fail();
        const body = parseFixture(response);
        if (service.negative_response !== undefined && matches(body, service.negative_response))
            return outcome("documented_negative_example");
        if (!matches(body, service.response))
            fail();
        let data;
        switch (service.projection) {
            case "obligation-list": {
                const items = list(body.ObligationsList);
                unique(items, "obligationId");
                data = {
                    obligations: items.map(item => ({
                        id: item.obligationId, name: item.obligationName, type: item.obligationType,
                    })), subject_echo_verified: false,
                };
                break;
            }
            case "station": {
                const station = fields(body.STATIONDATA);
                if (req.kraPin !== station.kraPin)
                    fail();
                data = { station_name: station.stationName, subject_echo_verified: true };
                break;
            }
            case "excise-list": {
                if (req.PINNo !== fields(body.PIN_Details).PINNo)
                    fail();
                const items = list(body.ExciseLicenceDetails);
                unique(items, "ExciseLicenceNo");
                data = {
                    licence_records: items.map(item => ({
                        class_of_goods: item.ClassOfGoods, issue_date: isoDate(asString(item.DateOfIssue)),
                        small_brewer: item.isSmallBrewer === "Y",
                    })), subject_echo_verified: true,
                };
                break;
            }
            default: return fail();
        }
        return { ...outcome("documented_positive_example"), data };
    }
    catch {
        return outcome("unrecognized_response");
    }
}
const services = registry();
const fixture = parseFixture(readFileSync(resolve("../../contracts/fixtures/phase2-vectors.json")), 262144);
if (fixture.version !== VERSION || fixture.synthetic_only !== true || !Array.isArray(fixture.vectors))
    fail();
const vectors = fixture.vectors;
const ids = new Set(vectors.map(v => v.id));
equal(ids.size, vectors.length);
for (const service of services.keys())
    if (!vectors.some(v => v.service === service))
        fail();
for (const vector of vectors) {
    // No raw input/output is printed on failure.
    const result = project(services, vector.service, Buffer.from(vector.request_json), vector.http_status, Buffer.from(vector.response_json));
    try {
        deepStrictEqual(result, vector.expected);
    }
    catch {
        throw new Error("Fixture mismatch: " + vector.id);
    }
}
const malformed = [
    Buffer.from('{"k":1,"k":2}'), Buffer.from("[]"), Buffer.from('{"k":Infinity}'),
    Buffer.from("{" + " ".repeat(LIMIT) + "}"), Buffer.from([255]),
    Buffer.from('{"nested":{"x":1,"\\u0078":2}}'), Buffer.from('{"x":1,}'),
    Buffer.from('{"x":01}'), Buffer.from('{"x":true}later'),
];
for (const raw of malformed)
    throws(() => parseFixture(raw), /./);
const positive = vectors.find(v => v.id === "station-positive");
notEqual(positive, undefined);
const duplicateReq = Buffer.from('{"kraPin":"A000000000B","kra\\u0050in":"A000000000B"}');
deepStrictEqual(project(services, positive.service, duplicateReq, positive.http_status, Buffer.from(positive.response_json)), outcome("invalid_request"));
equal(isoDate("29/02/2000"), "2000-02-29");
throws(() => isoDate("29/02/1900"));
throws(() => isoDate("01/01/0000"));
console.log(`${vectors.length} portable synthetic vectors, ${malformed.length} malformed JSON checks and 4 extra regressions passed; zero live services.`);
