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

var token = new OscuFixtureResponse(200, """{"access_token":"synthetic-token"}""");
var success = new OscuFixtureResponse(200, """{"fixture":true}""");
var tenant = new Dictionary<string, string> { ["tin"] = "synthetic-tin", ["bhfId"] = "00", ["cmcKey"] = "synthetic-cmc" };
var payload = JsonSerializer.SerializeToElement(new { synthetic = true });
DirectOscuClient Client(OscuFixtureTransport transport) => new("synthetic-key", "synthetic-secret", "synthetic-app", transport);
using var inventory = JsonDocument.Parse(File.ReadAllText(Path.Combine(AppContext.BaseDirectory, "inventory.json")));
var operations = inventory.RootElement.GetProperty("operations").EnumerateArray().ToArray();

foreach (var operation in operations)
{
    var id = operation.GetProperty("id").GetString()!;
    var path = operation.GetProperty("path").GetString()!;
    var mutates = operation.GetProperty("mutates").GetBoolean();
    var transport = new OscuFixtureTransport([token, success]);
    var client = Client(transport);
    Check(client.OperationCount == 23, $"{id}: count");
    if (mutates)
    {
        Raises<ArgumentException>(() => client.Invoke(id, payload, tenant), $"{id}: confirm");
        Check(transport.Requests.Count == 0, $"{id}: unconfirmed no dispatch");
    }
    var result = client.Invoke(id, payload, tenant, confirmMutation: mutates);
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
    Check(request.Body == payload.GetRawText(), $"{id}: payload");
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

foreach (var failure in new OscuFixtureResponse[] {
    new(301, "{}"), new(400, "{}"), new(401, "{}"), new(403, "{}"), new(409, "{}"), new(429, "{}"), new(500, "{}"),
    new(200, "not-json"), new(200, ""), new(204, null), new(200, "null"), new(200, "{}"),
    new(200, "[]"), new(200, "true"), new(200, new string('x', 65537)),
    new(200, null, TransportFailure: true)
})
{
    var transport = new OscuFixtureTransport([token, failure]);
    var client = Client(transport);
    try { client.Invoke("save-item", payload, tenant, confirmMutation: true); throw new InvalidOperationException("FAILED: mutation failure accepted"); }
    catch (OscuException e) { Check(e.OutcomeUnknown && e.Code == "oscu_outcome_unknown", "mutation conservative failure"); }
    Check(transport.Requests.Count == 2, "mutation never retries");
}

var readFailure = new OscuFixtureTransport([token, new OscuFixtureResponse(500, "{}")]);
try { Client(readFailure).Invoke("branch-list", payload, tenant); throw new InvalidOperationException("FAILED: read failure accepted"); }
catch (OscuException e) { Check(!e.OutcomeUnknown && e.Code == "oscu_request_rejected", "read failure classification"); }
Check(readFailure.Requests.Count == 2, "read no retry");

var authFailure = new OscuFixtureTransport([new OscuFixtureResponse(401, "{}")]);
try { Client(authFailure).Invoke("save-item", payload, tenant, true); throw new InvalidOperationException("FAILED: auth failure accepted"); }
catch (OscuException e) { Check(!e.OutcomeUnknown && e.Code == "oscu_auth_failed", "auth before write dispatch"); }
Check(authFailure.Requests.Count == 1, "auth failure prevents operation");

Console.WriteLine($"PASS: {assertions} synthetic OSCU assertions; 23 operation inventory, validation and no-retry failures");
