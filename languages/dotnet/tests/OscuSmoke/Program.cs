using System.Text.Json;
using KraProxy.Oscu;

var assertions = 0;
void Check(bool condition, string name)
{
    if (!condition) throw new InvalidOperationException($"FAILED: {name}");
    assertions++;
}
void Raises<T>(Action action, string name) where T : Exception
{
    try { action(); }
    catch (T) { assertions++; return; }
    throw new InvalidOperationException($"FAILED: {name}");
}

var token = new OscuFixtureResponse(200, """{"access_token":"synthetic-token","expires_in":3600}""");
var success = new OscuFixtureResponse(200, """{"fixture":true}""");
var tenant = new Dictionary<string, string> { ["tin"] = "synthetic-tin", ["bhfId"] = "00", ["cmcKey"] = "synthetic-cmc" };
var payload = JsonSerializer.SerializeToElement(new { synthetic = true });
DirectOscuClient Client(OscuFixtureTransport transport) => new("synthetic-key", "synthetic-secret", "synthetic-app", transport);
using var inventory = JsonDocument.Parse(File.ReadAllText(Path.Combine(AppContext.BaseDirectory, "inventory.json")));
var operations = inventory.RootElement.GetProperty("operations").EnumerateArray().ToArray();
using var examples = JsonDocument.Parse(File.ReadAllText(Path.Combine(AppContext.BaseDirectory, "phase4-oscu-examples.json")));
var exampleRoot = examples.RootElement;
var exampleOperations = exampleRoot.GetProperty("operations").EnumerateArray()
    .ToDictionary(x => x.GetProperty("id").GetString()!, StringComparer.Ordinal);
Check(exampleRoot.GetProperty("scope").GetString() == "offline-example-shape-only", "example scope");
Check(exampleRoot.GetProperty("base_url").GetString() == inventory.RootElement.GetProperty("base_url").GetString(), "collection base");
Check(exampleOperations.Count == 23 && operations.Length == 23, "23 canonical examples");
Check(exampleOperations.Values.Count(x => x.GetProperty("mutates").GetBoolean()) == 11, "11 mutating examples");
var insurance = exampleOperations["branch-insurance-information"];
Check(!insurance.GetProperty("raw_json_valid").GetBoolean(), "insurance example raw JSON malformed");
Check(insurance.GetProperty("payload").TryGetProperty("isrccNm", out _), "insurance field preserved from malformed example, not verified schema");
Check(exampleOperations["select-sales-transactions"].GetProperty("non_variable_headers").EnumerateArray()
    .Select(x => x.GetString()).SequenceEqual(new[] { "bhfId" }), "collection header discrepancy retained");
var failures = new OscuFixtureResponse[] {
    new(301, "{}"), new(400, "{}"), new(401, "{}"), new(403, "{}"), new(409, "{}"), new(429, "{}"), new(500, "{}"),
    new(200, "not-json"), new(200, ""), new(204, null), new(200, "null"), new(200, "{}"),
    new(200, "[]"), new(200, "true"), new(200, new string('x', 65537)),
    new(200, null, TransportFailure: true)
};

foreach (var operation in operations)
{
    var id = operation.GetProperty("id").GetString()!;
    var path = operation.GetProperty("path").GetString()!;
    var mutates = operation.GetProperty("mutates").GetBoolean();
    var example = exampleOperations[id];
    var examplePayload = example.GetProperty("payload");
    Check(examplePayload.ValueKind == JsonValueKind.Object, $"{id}: example object");
    Check(example.GetProperty("method").GetString() == operation.GetProperty("method").GetString(), $"{id}: collection method");
    Check(example.GetProperty("path").GetString() == path, $"{id}: collection path");
    Check(example.GetProperty("mutates").GetBoolean() == mutates, $"{id}: collection effect classification");
    Check(example.GetProperty("headers").EnumerateArray().Select(x => x.GetString())
        .SequenceEqual(operation.GetProperty("headers").EnumerateArray().Select(x => x.GetString())), $"{id}: collection headers");
    Check(example.GetProperty("response_examples").GetInt32() == 0, $"{id}: no official response example");
    var transport = new OscuFixtureTransport([token, success]);
    var client = Client(transport);
    Check(client.OperationCount == 23, $"{id}: count");
    if (mutates)
    {
        Raises<ArgumentException>(() => client.Invoke(id, examplePayload, tenant), $"{id}: confirm");
        Check(transport.Requests.Count == 0, $"{id}: unconfirmed no dispatch");
    }
    var result = client.Invoke(id, examplePayload, tenant, confirmMutation: mutates);
    Check(result.GetProperty("fixture").GetBoolean(), $"{id}: synthetic success");
    Check(transport.Requests.Count == 2, $"{id}: token + exactly one request");
    var auth = transport.Requests[0];
    Check(auth.Method == "GET" && auth.Url == "https://sbx.kra.go.ke/v1/token/generate?grant_type=client_credentials", $"{id}: token endpoint");
    Check(auth.Headers["Authorization"] == "Basic " + Convert.ToBase64String(System.Text.Encoding.UTF8.GetBytes("synthetic-key:synthetic-secret")), $"{id}: basic");
    var request = transport.Requests[1];
    Check(request.Method == "POST" && request.Url == "https://sbx.kra.go.ke/etims-oscu/api/v1" + path, $"{id}: operation target");
    Check(request.Headers["Authorization"] == "Bearer synthetic-token", $"{id}: bearer");
    Check(request.Headers["Content-Type"] == "application/json" && request.Headers["apigee_app_id"] == "synthetic-app", $"{id}: headers");
    var required = operation.GetProperty("headers").EnumerateArray().Select(x => x.GetString()!).ToHashSet();
    foreach (var header in required)
        Check(request.Headers.ContainsKey(header), $"{id}: {header}");
    foreach (var header in tenant)
        Check(required.Contains(header.Key) == request.Headers.ContainsKey(header.Key), $"{id}: context scope {header.Key}");
    Check(request.Headers.Keys.ToHashSet(StringComparer.Ordinal).SetEquals(required.Concat(new[] { "Authorization", "Accept", "Content-Type" })), $"{id}: exact header set");
    Check(request.Headers["Accept"] == "application/json", $"{id}: accept");
    foreach (var header in tenant)
        if (required.Contains(header.Key))
            Check(request.Headers[header.Key] == header.Value, $"{id}: fixture context value {header.Key}");
    Check(request.Body == examplePayload.GetRawText(), $"{id}: exact redacted example payload");
    if (mutates)
    {
        foreach (var failure in failures)
        {
            // Queue an extra successful response: even if recovery is possible,
            // an uncertain write must not automatically replay.
            var failingTransport = new OscuFixtureTransport([token, failure, token, success]);
            try { Client(failingTransport).Invoke(id, examplePayload, tenant, true); throw new InvalidOperationException($"FAILED: {id} mutation failure accepted"); }
            catch (OscuException e) { Check(e.OutcomeUnknown && e.Code == "oscu_outcome_unknown", $"{id}: conservative mutation failure"); }
            Check(failingTransport.Requests.Count == 2, $"{id}: mutation never retries");
        }
    }
}

var none = new OscuFixtureTransport([]);
var reject = Client(none);
Raises<ArgumentException>(() => reject.Invoke("not-real", payload, tenant), "unknown operation");
Raises<ArgumentException>(() => reject.Invoke("branch-list", JsonSerializer.SerializeToElement(new[] { 1 }), tenant), "nonobject payload");
Raises<ArgumentException>(() => reject.Invoke("branch-list", JsonSerializer.SerializeToElement(new string('x', 65537)), tenant), "nonobject oversized payload");
Raises<ArgumentException>(() => reject.Invoke("branch-list", JsonSerializer.SerializeToElement(new { big = new string('x', 65537) }), tenant), "oversized object");
Raises<ArgumentException>(() => reject.Invoke("branch-list", payload), "missing context");
Raises<ArgumentException>(() => reject.Invoke("branch-list", payload, new Dictionary<string, string>(tenant) { ["cmcKey"] = "bad\r\nheader" }), "invalid context");
Check(none.Requests.Count == 0, "validation before dispatch");

var readFailure = new OscuFixtureTransport([token, new OscuFixtureResponse(500, "{}")]);
try { Client(readFailure).Invoke("branch-list", payload, tenant); throw new InvalidOperationException("FAILED: read failure accepted"); }
catch (OscuException e) { Check(!e.OutcomeUnknown && e.Code == "oscu_request_rejected", "read failure classification"); }
Check(readFailure.Requests.Count == 2, "read no retry");

var invalidAuth = new OscuFixtureResponse[]
{
    new(401, "{}"), new(500, "{}"), new(302, "{}"),
    new(200, null, TransportFailure: true), new(200, null),
    new(200, ""), new(200, "[]"), new(200, "true"),
    new(200, """{"access_token":"token"}"""),
    new(200, """{"access_token":"token","expires_in":0}"""),
    new(200, """{"access_token":"token","expires_in":-1}"""),
    new(200, """{"access_token":"token","expires_in":86401}"""),
    new(200, """{"access_token":"token","expires_in":"0"}"""),
    new(200, """{"access_token":"token","expires_in":"86401"}"""),
    new(200, """{"access_token":"token","expires_in":1.5}"""),
    new(200, """{"access_token":"token","expires_in":1e3}"""),
    new(200, """{"access_token":"token","expires_in":"1.5"}"""),
    new(200, """{"access_token":"token","expires_in":" 3600 "}"""),
    new(200, """{"access_token":"token","expires_in":"03600"}"""),
    new(200, """{"access_token":"token","expires_in":true}"""),
    new(200, """{"access_token":"token","expires_in":null}"""),
    new(200, """{"access_token":1,"expires_in":3600}"""),
    new(200, """{"access_token":"","expires_in":3600}"""),
    new(200, """{"access_token":"a b","expires_in":3600}"""),
    new(200, """{"access_token":"a\r\nb","expires_in":3600}"""),
    new(200, """{"access_token":"a=b","expires_in":3600}"""),
    new(200, """{"access_token":"a,b","expires_in":3600}"""),
    new(200, """{"access_token":"é","expires_in":3600}"""),
    new(200, """{"access_token":"token","access\u005ftoken":"different","expires_in":3600}"""),
    new(200, """{"access_token":"token","expires_in":1,"expires\u005fin":3600}"""),
    new(200, """{"access_token":"token","expires_in":3600,"metadata":{"x":1,"x":2}}"""),
    new(200, """{"access_token":"token","expires_in":3600} trailing"""),
    new(200, JsonSerializer.Serialize(new { access_token = new string('a', 4097), expires_in = 3600 })),
    new(200, JsonSerializer.Serialize(new { access_token = "token", expires_in = 3600, data = new string('a', 65537) }))
};
foreach (var failure in invalidAuth)
{
    var authFailure = new OscuFixtureTransport([failure, token, success]);
    try { Client(authFailure).Invoke("save-item", payload, tenant, true); throw new InvalidOperationException("FAILED: auth failure accepted"); }
    catch (OscuException e) { Check(!e.OutcomeUnknown && e.Code == "oscu_auth_failed", "auth before write dispatch"); }
    Check(authFailure.Requests.Count == 1, "auth failure prevents operation, refresh or replay");
}
foreach (var ttl in new[] { "1", "86400", "\"1\"", "\"3600\"", "\"86400\"" })
{
    var validAuth = new OscuFixtureTransport([new(200, "{\"access_token\":\"a-._~+/=\",\"expires_in\":" + ttl + "}"), success]);
    Check(Client(validAuth).Invoke("branch-list", payload, tenant).GetProperty("fixture").GetBoolean(), "valid expiry and bearer syntax");
    Check(validAuth.Requests[1].Headers["Authorization"] == "Bearer a-._~+/=", "exact bearer");
}
var lifecycle = new OscuFixtureTransport([token, success, new(200, """{"access_token":"next-token","expires_in":3600}"""), success]);
var lifecycleClient = Client(lifecycle);
lifecycleClient.Invoke("branch-list", payload, tenant);
lifecycleClient.Invoke("branch-list", payload, tenant);
Check(lifecycle.Requests.Count == 4, "two explicit operations each freshly authenticate");
Check(lifecycle.Requests[0].Method == "GET" && lifecycle.Requests[2].Method == "GET", "each operation gets fresh fixture token");
Check(lifecycle.Requests[1].Headers["Authorization"] == "Bearer synthetic-token" &&
      lifecycle.Requests[3].Headers["Authorization"] == "Bearer next-token", "no stale cached token");
var rejectedRead = new OscuFixtureTransport([token, new(401, "{}"), token, success]);
try { Client(rejectedRead).Invoke("branch-list", payload, tenant); throw new InvalidOperationException("FAILED: read 401 accepted"); }
catch (OscuException e) { Check(!e.OutcomeUnknown && e.Code == "oscu_request_rejected", "operation read 401 classification"); }
Check(rejectedRead.Requests.Count == 2, "operation 401 never refreshes or replays");

using var tokenVectors = JsonDocument.Parse(File.ReadAllText(Path.Combine(AppContext.BaseDirectory, "phase5-oscu-token-vectors.json")));
Check(tokenVectors.RootElement.GetProperty("scope").GetString() == "synthetic-token-fixture-only", "shared token vector scope");
var cases = tokenVectors.RootElement.GetProperty("cases").EnumerateArray().ToArray();
Check(cases.Length == 57 && cases.Select(x => x.GetProperty("id").GetString()).Distinct().Count() == 57, "57 unique shared token vectors");
var accepted = 0;
foreach (var vector in cases)
{
    var id = vector.GetProperty("id").GetString()!;
    var expected = vector.GetProperty("accepted").GetBoolean();
    var body = vector.GetProperty("body").GetString();
    var transport = new OscuFixtureTransport([new(vector.GetProperty("http_status").GetInt32(), body), success, token, success]);
    try
    {
        var result = Client(transport).Invoke("save-item", payload, tenant, true);
        Check(expected && result.GetProperty("fixture").GetBoolean(), $"{id}: shared accepted vector");
        using var validBody = JsonDocument.Parse(body!);
        Check(transport.Requests[1].Headers["Authorization"] == "Bearer " + validBody.RootElement.GetProperty("access_token").GetString(), $"{id}: exact bearer forwarding");
        accepted++;
    }
    catch (OscuException error)
    {
        Check(!expected && !error.OutcomeUnknown && error.Code == "oscu_auth_failed", $"{id}: shared rejected vector");
    }
    Check(transport.Requests.Count == (expected ? 2 : 1), $"{id}: auth and operation dispatch count without replay");
}
Check(accepted == 9, "9 accepted shared vectors");
// Additional byte boundary checks use the same SDK without replacing any vector.
var tokenBody = "{\"access_token\":\"token\",\"expires_in\":3600,\"padding\":\"\"}";
var paddedBody = tokenBody.Replace("\"padding\":\"\"", "\"padding\":\"" + new string('x', 16384 - tokenBody.Length) + "\"");
Check(System.Text.Encoding.UTF8.GetByteCount(paddedBody) == 16384, "16 KiB exact token envelope");
Check(Client(new OscuFixtureTransport([new(200, paddedBody), success])).Invoke("branch-list", payload, tenant).GetProperty("fixture").GetBoolean(), "16 KiB accepted");
var tooLarge = new OscuFixtureTransport([new(200, paddedBody + " "), success]);
try { Client(tooLarge).Invoke("branch-list", payload, tenant); throw new InvalidOperationException("FAILED: oversized token envelope"); }
catch (OscuException e) { Check(!e.OutcomeUnknown && e.Code == "oscu_auth_failed", "16385 bytes rejected"); }
Check(tooLarge.Requests.Count == 1, "oversized token prevents operation");
Console.WriteLine($"PASS: 57 shared token vectors ({accepted} accepted); exact 16 KiB token response limit");

Console.WriteLine($"PASS: {assertions} synthetic OSCU assertions; 23 official redacted example shapes (11 writes), validation and no-retry failures");
