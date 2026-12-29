import test from "node:test";
import assert from "node:assert/strict";
import { parseLine, StateFixtureDriver } from "./driver.js";
test("fixture config rejects arbitrary connection details", () => {
    const env = {
        KRA_PHASE3_FIXTURE: "1", KRA_PHASE3_HOST: "127.0.0.1", KRA_PHASE3_PORT: "12345",
        KRA_PHASE3_DATABASE: "kra_phase3_fixture", KRA_PHASE3_USER: "fixture_dispatch_login",
        KRA_PHASE3_PASSWORD: "fixture-value"
    };
    assert.doesNotThrow(() => new StateFixtureDriver(env));
    for (const [key, value] of [
        ["KRA_PHASE3_FIXTURE", "0"], ["KRA_PHASE3_HOST", "example.invalid"], ["KRA_PHASE3_PORT", "65536"],
        ["KRA_PHASE3_DATABASE", "postgres"], ["KRA_PHASE3_USER", "other"],
        ["KRA_PHASE3_PASSWORD", ""], ["PGHOST", "example.invalid"]
    ])
        assert.throws(() => new StateFixtureDriver({ ...env, [key]: value }));
});
test("bounded strict flat JSON", () => {
    for (const raw of [
        Buffer.from('{"action":"dispatch","actio\\u006e":"finish"}'), Buffer.from("null"),
        Buffer.from("{}"), Buffer.from("[0]"), Buffer.alloc(8193, 48), Buffer.from([255])
    ])
        assert.throws(() => parseLine(raw));
});
