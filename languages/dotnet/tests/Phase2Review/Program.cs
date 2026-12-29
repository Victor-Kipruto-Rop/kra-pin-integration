using System.Text;
using System.Text.Json;
using KraProxy.OfflineReview;

var app = new OfflineReview(File.ReadAllBytes(Path.Combine(AppContext.BaseDirectory, "registry.json")));
using var vectors = JsonDocument.Parse(File.ReadAllBytes(Path.Combine(AppContext.BaseDirectory, "vectors.json")));
var root = vectors.RootElement;
if (root.GetProperty("version").GetString() != OfflineReview.Version ||
    root.GetProperty("synthetic_only").ValueKind != JsonValueKind.True)
    throw new InvalidOperationException("Unexpected synthetic suite.");
var count = 0;
foreach (var vector in root.GetProperty("vectors").EnumerateArray())
{
    var actual = app.Evaluate(
        vector.GetProperty("service").GetString()!,
        Encoding.UTF8.GetBytes(vector.GetProperty("request_json").GetString()!),
        vector.GetProperty("http_status"),
        Encoding.UTF8.GetBytes(vector.GetProperty("response_json").GetString()!));
    Check(actual, vector.GetProperty("expected"), vector.GetProperty("id").GetString()!);
    count++;
}
if (count != 52) throw new InvalidOperationException("Unexpected vector count.");

const string Service = "fetch-taxpayer-obligations";
var validRequest = Encoding.UTF8.GetBytes("""{"taxPayerPin":"A000000000B"}""");
var validResponse = Encoding.UTF8.GetBytes("""{"ResponseCode":"20000","ResponseMsg":"fixture","Status":"OK","ObligationsList":[]}""");
var status = JsonSerializer.SerializeToElement(200);
void CheckRaw(byte[] request, JsonElement httpStatus, byte[] response, string outcome, string name)
    => Check(app.Evaluate(Service, request, httpStatus, response),
             JsonSerializer.SerializeToElement(new { outcome, synthetic = true }), name);

// Five malformed raw JSON cases beyond the canonical vectors, including escaped
// equivalent property names and errors before the provider-response projection.
CheckRaw(Encoding.UTF8.GetBytes("""{"taxPayerPin":"A000000000B","\u0074axPayerPin":"A000000000B"}"""), status,
    validResponse, "invalid_request", "escaped duplicate request key");
CheckRaw(validRequest, status,
    Encoding.UTF8.GetBytes("""{"ResponseCode":"20000","ResponseMsg":"fixture","Status":"OK","ObligationsList":[{"obligationId":"A","\u006fbligationId":"B","obligationName":"x","obligationType":"NRM"}]}"""),
    "unrecognized_response", "escaped nested duplicate response key");
CheckRaw(validRequest, status, Encoding.UTF8.GetBytes("{}{}"), "unrecognized_response", "trailing JSON values");
CheckRaw([0x7b, 0xff, 0x7d], status, validResponse, "invalid_request", "invalid UTF-8");
CheckRaw(validRequest, status, Enumerable.Repeat((byte)' ', 65_537).ToArray(), "unrecognized_response", "oversized response");

// Additional strict status and JSON escape boundary checks.
foreach (var raw in new[] { "200.0", "2e2", "\"200\"", "true", "null" })
{
    using var badStatus = JsonDocument.Parse(raw);
    CheckRaw(validRequest, badStatus.RootElement, validResponse, "unrecognized_response", "wrong HTTP status type");
}
CheckRaw(validRequest, status, Encoding.UTF8.GetBytes("""{"ResponseCode":"20000","ResponseMsg":"\ud800","Status":"OK","ObligationsList":[]}"""),
    "unrecognized_response", "unpaired surrogate");
Console.WriteLine($"PASS: {count}/52 native offline vectors; 5 malformed raw JSON cases; 6 additional strict boundary cases");

static void Check(JsonElement actual, JsonElement expected, string name)
{
    if (!JsonElement.DeepEquals(actual, expected)) throw new InvalidOperationException($"Fixture assertion failed: {name}");
}
