using System.Diagnostics;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;

const int MaxBody = 65536;
const int RequestsPerWindow = 30;
var environment = Environment.GetEnvironmentVariable("KRA_ENVIRONMENT") ?? "sandbox";
var mock = Environment.GetEnvironmentVariable("KRA_MOCK") ?? "true";
if (environment != "sandbox" || mock != "true")
    throw new InvalidOperationException("Only offline sandbox mock mode is implemented; production and real KRA requests are disabled.");

var rawKeys = Environment.GetEnvironmentVariable("PROXY_API_KEYS") ?? "";
var keys = rawKeys.Split(',', StringSplitOptions.TrimEntries | StringSplitOptions.RemoveEmptyEntries);
if (keys.Length is 0 or > 100 || keys.Any(k => k.Length is < 32 or > 256))
    throw new InvalidOperationException("Configure one to 100 proxy API keys of 32-256 characters.");

static string Hash(string input) => Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes(input)));
var hashes = keys.Select(Hash).ToHashSet(StringComparer.Ordinal);
var scopes = new Dictionary<string, HashSet<string>>(StringComparer.Ordinal);
try
{
    using var doc = JsonDocument.Parse(Environment.GetEnvironmentVariable("PROXY_API_KEY_SCOPES_JSON") ?? "{}");
    if (doc.RootElement.ValueKind != JsonValueKind.Object) throw new JsonException();
    foreach (var item in doc.RootElement.EnumerateObject())
    {
        if (!hashes.Contains(item.Name) || item.Value.ValueKind != JsonValueKind.Array)
            throw new JsonException();
        var allowed = new HashSet<string>(StringComparer.Ordinal);
        foreach (var service in item.Value.EnumerateArray())
        {
            if (service.ValueKind != JsonValueKind.String || !Catalog.Services.ContainsKey(service.GetString()!))
                throw new JsonException();
            if (!allowed.Add(service.GetString()!)) throw new JsonException();
        }
        if (allowed.Count == 0 || !scopes.TryAdd(item.Name, allowed)) throw new JsonException();
    }
    if (!hashes.SetEquals(scopes.Keys)) throw new JsonException();
}
catch (JsonException)
{
    throw new InvalidOperationException("PROXY_API_KEY_SCOPES_JSON must map each configured key's lowercase SHA256 hash to a nonempty array of unique known service IDs.");
}
var portValue = Environment.GetEnvironmentVariable("PORT") ?? "8000";
if (!int.TryParse(portValue, out var port) || port is < 1 or > 65535)
    throw new InvalidOperationException("PORT must be between 1 and 65535.");

var builder = WebApplication.CreateBuilder(args);
builder.Logging.ClearProviders();
builder.WebHost.ConfigureKestrel(options =>
{
    options.ListenAnyIP(port);
    options.AddServerHeader = false;
    options.Limits.MaxRequestBodySize = MaxBody;
    options.Limits.RequestHeadersTimeout = TimeSpan.FromSeconds(10);
    options.Limits.KeepAliveTimeout = TimeSpan.FromSeconds(15);
    options.Limits.MaxConcurrentConnections = 128;
});
var app = builder.Build();
app.Use(async (context, next) =>
{
    context.Response.Headers.CacheControl = "no-store";
    context.Response.Headers.XContentTypeOptions = "nosniff";
    await next();
});
var rateLock = new object();
var windows = new Dictionary<string, (long Start, int Used)>(StringComparer.Ordinal);
IResult Error(int status, string code, string message) => Results.Json(new { error = new { code, message } }, statusCode: status);
IResult? Gate(HttpContext ctx, string service)
{
    if (!ctx.Request.Headers.TryGetValue("X-API-Key", out var provided) || provided.Count != 1)
        return Error(401, "unauthorized", "Missing or invalid proxy API key.");
    var supplied = provided.ToString();
    if (supplied.Length is < 32 or > 256)
        return Error(401, "unauthorized", "Missing or invalid proxy API key.");
    var digest = SHA256.HashData(Encoding.UTF8.GetBytes(supplied));
    string? caller = null;
    foreach (var known in hashes)
    {
        if (CryptographicOperations.FixedTimeEquals(digest, Convert.FromHexString(known)))
            caller = known;
    }
    if (caller is null) return Error(401, "unauthorized", "Missing or invalid proxy API key.");
    if (!Catalog.Services.ContainsKey(service)) return Error(404, "unknown_service", "Unknown KRA service.");
    if (!scopes[caller].Contains(service)) return Error(403, "forbidden", "API key lacks the service scope.");
    lock (rateLock)
    {
        var now = Stopwatch.GetTimestamp();
        if (!windows.TryGetValue(caller, out var window) || Stopwatch.GetElapsedTime(window.Start, now) >= TimeSpan.FromMinutes(1))
            window = (now, 0);
        if (window.Used >= RequestsPerWindow)
        {
            ctx.Response.Headers.RetryAfter = "60";
            return Error(429, "rate_limited", "Rate limit exceeded.");
        }
        windows[caller] = (window.Start, window.Used + 1);
    }
    return null;
}

async Task<(JsonDocument? Document, IResult? Error)> ReadBody(HttpContext ctx)
{
    if (ctx.Request.ContentLength > MaxBody)
        return (null, Error(413, "request_too_large", "Request body exceeds 64 KiB."));
    if (!ctx.Request.HasJsonContentType())
        return (null, Error(415, "unsupported_media_type", "Expected a JSON object."));
    try
    {
        var buffer = new byte[8192];
        using var body = new MemoryStream();
        while (true)
        {
            var count = await ctx.Request.Body.ReadAsync(buffer, ctx.RequestAborted);
            if (count == 0) break;
            if (body.Length + count > MaxBody)
                return (null, Error(413, "request_too_large", "Request body exceeds 64 KiB."));
            body.Write(buffer, 0, count);
        }
        var doc = JsonDocument.Parse(body.ToArray(), new JsonDocumentOptions { MaxDepth = 32 });
        if (doc.RootElement.ValueKind != JsonValueKind.Object || doc.RootElement.EnumerateObject().GroupBy(p => p.Name, StringComparer.Ordinal).Any(g => g.Count() > 1))
        {
            doc.Dispose();
            return (null, Error(422, "invalid_input", "Expected a JSON object without duplicate properties."));
        }
        return (doc, null);
    }
    catch (BadHttpRequestException ex) when (ex.StatusCode == 413)
    {
        return (null, Error(413, "request_too_large", "Request body exceeds 64 KiB."));
    }
    catch (JsonException) { return (null, Error(422, "invalid_input", "Invalid JSON object.")); }
}

static bool Consent(JsonElement body) => body.TryGetProperty("consent", out var consent) && consent.ValueKind == JsonValueKind.True;
static string? StringField(JsonElement body, string field) =>
    body.TryGetProperty(field, out var value) && value.ValueKind == JsonValueKind.String ? value.GetString() : null;

app.MapGet("/health", () => Results.Json(new { status = "ok", environment, mock = true, services = Catalog.Services.Count }));
app.MapPost("/v1/kra/{service}", async (HttpContext ctx, string service) =>
{
    if (Gate(ctx, service) is { } denied) return denied;
    var (doc, bad) = await ReadBody(ctx);
    if (bad is not null) return bad;
    using var request = doc!;
    var body = request.RootElement;
    if (!Consent(body)) return Error(400, "consent_required", "consent must be true.");
    if (!body.TryGetProperty("payload", out var payload) || payload.ValueKind != JsonValueKind.Object)
        return Error(422, "invalid_payload", "payload must be a JSON object.");
    if (Catalog.Services[service] && (!ctx.Request.Headers.TryGetValue("Idempotency-Key", out var idem) ||
        idem.Count != 1 || !Regex.IsMatch(idem.ToString(), @"\A[A-Za-z0-9._-]{16,128}\z", RegexOptions.CultureInvariant)))
        return Error(400, "idempotency_required", "Idempotency-Key must be 16-128 URL-safe characters.");
    return Error(501, "offline_only", "No approved upstream contract is configured. This template never submits KRA operations.");
});

async Task<IResult> Verify(HttpContext ctx, bool byId)
{
    if (Gate(ctx, byId ? "pin-checker-by-id" : "pin-checker-by-pin") is { } denied) return denied;
    var (doc, bad) = await ReadBody(ctx);
    if (bad is not null) return bad;
    using var request = doc!;
    var body = request.RootElement;
    if (!Consent(body)) return Error(400, "consent_required", "consent must be true.");
    var identifier = StringField(body, byId ? "taxpayer_id" : "pin")?.Trim().ToUpperInvariant();
    if (identifier is null || !Regex.IsMatch(identifier, byId ? @"\A[A-Z0-9]{5,20}\z" : @"\A[A-Z0-9]{9,20}\z", RegexOptions.CultureInvariant))
        return Error(422, "invalid_identifier", "Invalid identifier format.");
    var taxpayerType = body.TryGetProperty("taxpayer_type", out _) ? StringField(body, "taxpayer_type")?.Trim().ToUpperInvariant() : "KE";
    if (byId && taxpayerType != "KE") return Error(422, "invalid_taxpayer_type", "Only the synthetic KE fixture is supported.");
    var found = identifier == (byId ? "00000000" : "A000000000B");
    return Results.Json(new { found, pin = found ? "A000000000B" : null, taxpayer_name = found ? "DEMO T*****" : null, environment, mock = true, raw = (object?)null });
}
app.MapPost("/v1/pin/verify", (Delegate)((HttpContext ctx) => Verify(ctx, false)));
app.MapPost("/v1/pin/verify-by-id", (Delegate)((HttpContext ctx) => Verify(ctx, true)));
Console.WriteLine($"KRA offline mock listening on port {port}");
app.Run();
