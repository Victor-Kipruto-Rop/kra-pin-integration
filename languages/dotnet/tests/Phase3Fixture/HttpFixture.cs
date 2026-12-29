using System.Globalization;
using System.Net;
using System.Net.Http.Headers;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using KraProxy;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Http;
using Microsoft.Extensions.Logging;

internal static partial class FixtureCli
{
    private const int MaxHttpBody = 8192;
    private const string ReadService = "pin-checker-by-pin";
    private const string WriteService = "nil-return-filing";
    private static readonly string[] PayloadKeys = ["subject", "branch", "device", "purpose", "value"];

    [GeneratedRegex(@"\Afixture-key-[0-9a-f]{64}\z", RegexOptions.CultureInvariant)]
    private static partial Regex FixtureKeyPattern();

    [GeneratedRegex(@"\Afixture-[a-z0-9-]{1,64}\z", RegexOptions.CultureInvariant)]
    private static partial Regex FixtureValuePattern();

    [GeneratedRegex(@"\A[A-Za-z0-9._:-]{16,128}\z", RegexOptions.CultureInvariant)]
    private static partial Regex HttpIdemPattern();

    private static int RequiredPort(string envName)
    {
        var value = Environment.GetEnvironmentVariable(envName);
        if (string.IsNullOrEmpty(value) || value.Length > 5 || value[0] == '0' ||
            value.Any(c => c is < '0' or > '9') ||
            !int.TryParse(value, NumberStyles.None, CultureInfo.InvariantCulture, out var port) || port is < 1 or > 65535)
            throw new InvalidDataException();
        return port;
    }

    private static string RequiredDigest(string envName)
    {
        var value = Environment.GetEnvironmentVariable(envName);
        if (value is null || !DigestPattern().IsMatch(value)) throw new InvalidDataException();
        return value;
    }

    internal static async Task<int> RunHttp()
    {
        try
        {
            if (Environment.GetEnvironmentVariable("KRA_PHASE3_HTTP") != "1")
                throw new InvalidDataException();
            var connectionString = ConnectionString(); // Requires fixture flag + strict DB environment.
            var port = RequiredPort("KRA_PHASE3_HTTP_PORT");
            var effectPort = RequiredPort("KRA_PHASE3_EFFECT_PORT");
            var effectToken = RequiredDigest("KRA_PHASE3_EFFECT_TOKEN");
            var hmacKey = Convert.FromHexString(RequiredDigest("KRA_PHASE3_HMAC_KEY"));

            // Only explicit loopback endpoint and transport; do not use
            // environment proxy/redirect/default credentials or app configuration.
            using var effect = new HttpClient(new SocketsHttpHandler
            {
                AllowAutoRedirect = false,
                UseProxy = false,
                UseCookies = false,
                Credentials = null,
                ConnectTimeout = TimeSpan.FromSeconds(3)
            }) { Timeout = TimeSpan.FromSeconds(5) };
            var effectUri = new Uri($"http://127.0.0.1:{effectPort}/effect");

            var builder = WebApplication.CreateBuilder(new WebApplicationOptions { Args = [] });
            builder.Configuration.Sources.Clear();
            builder.Logging.ClearProviders();
            builder.WebHost.ConfigureKestrel(options =>
            {
                options.Listen(IPAddress.Loopback, port);
                options.AddServerHeader = false;
                options.Limits.RequestHeadersTimeout = TimeSpan.FromSeconds(10);
                options.Limits.KeepAliveTimeout = TimeSpan.FromSeconds(10);
                options.Limits.MaxRequestBodySize = MaxHttpBody + 1;
                options.Limits.MaxConcurrentConnections = 128;
            });
            var app = builder.Build();
            app.Use(async (context, next) =>
            {
                context.Response.Headers.CacheControl = "no-store";
                context.Response.Headers.XContentTypeOptions = "nosniff";
                try { await next(); }
                catch
                {
                    if (context.Response.HasStarted) return;
                    await HttpError(503, "unavailable").ExecuteAsync(context);
                }
            });
            app.MapGet("/health", () => Results.Json(new { status = "ok", mock = true, environment = "sandbox" }));
            CatalogRoute.Map(app, (ctx, service) =>
                FixtureHttpRequest(ctx, service, connectionString, hmacKey, effect, effectUri, effectToken));
            app.MapFallback((HttpContext ctx) => HttpError(404, "not_found"));
            await app.RunAsync();
            return 0;
        }
        catch
        {
            Emit(new { error = "invalid" });
            return 2;
        }
    }

    private static IResult HttpError(int status, string error)
        => Results.Json(new { error }, statusCode: status);

    private static IResult Success(string status)
        => Results.Json(new { status, mock = true });

    private static string DigestHmac(byte[] key, string domain, params string[] parts)
    {
        var message = string.Join('\0', new[] { "kra-http-fixture-v1", domain }.Concat(parts));
        return Convert.ToHexStringLower(HMACSHA256.HashData(key, Encoding.UTF8.GetBytes(message)));
    }

    private static Dictionary<string, JsonElement> ObjectFields(JsonElement element)
    {
        if (element.ValueKind != JsonValueKind.Object) throw new InvalidDataException();
        var fields = new Dictionary<string, JsonElement>(StringComparer.Ordinal);
        foreach (var property in element.EnumerateObject())
            if (!fields.TryAdd(property.Name, property.Value)) throw new InvalidDataException();
        return fields;
    }

    private static async Task<(Dictionary<string, string>? Payload, int? ErrorStatus)> ReadFixtureBody(HttpContext ctx)
    {
        if (ctx.Request.ContentLength > MaxHttpBody) return (null, 422);
        try
        {
            using var body = new MemoryStream(MaxHttpBody);
            var buffer = new byte[4096];
            while (true)
            {
                var n = await ctx.Request.Body.ReadAsync(buffer, ctx.RequestAborted);
                if (n == 0) break;
                if (body.Length + n > MaxHttpBody) return (null, 422);
                body.Write(buffer, 0, n);
            }
            var bytes = body.ToArray();
            _ = StrictUtf8.GetCharCount(bytes);
            using var doc = JsonDocument.Parse(bytes, new JsonDocumentOptions { MaxDepth = 4 });
            var root = ObjectFields(doc.RootElement);
            if (root.Keys.Any(k => k is not ("consent" or "payload"))) return (null, 422);
            if (!root.TryGetValue("consent", out var consent) || consent.ValueKind == JsonValueKind.False) return (null, 400);
            if (consent.ValueKind != JsonValueKind.True ||
                root.Count != 2 || !root.TryGetValue("payload", out var payload)) return (null, 422);
            var fields = ObjectFields(payload);
            if (fields.Count != PayloadKeys.Length || PayloadKeys.Any(k => !fields.ContainsKey(k))) return (null, 422);
            var result = new Dictionary<string, string>(StringComparer.Ordinal);
            foreach (var (key, value) in fields)
            {
                if (value.ValueKind != JsonValueKind.String ||
                    value.GetString() is not { } text || !FixtureValuePattern().IsMatch(text))
                    return (null, 422);
                result.Add(key, text);
            }
            return (result, null);
        }
        catch (Exception ex) when (ex is BadHttpRequestException or JsonException or DecoderFallbackException or InvalidOperationException or InvalidDataException)
        {
            return (null, 422);
        }
    }

    private static async Task<bool> SimulatedEffect(HttpClient client, Uri uri, string token, bool write)
    {
        try
        {
            using var request = new HttpRequestMessage(HttpMethod.Post, uri)
            {
                Content = new StringContent(write ? "{\"kind\":\"write\"}" : "{\"kind\":\"read\"}", Encoding.UTF8, "application/json")
            };
            request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", token);
            using var response = await client.SendAsync(request, HttpCompletionOption.ResponseHeadersRead);
            return response.StatusCode == HttpStatusCode.NoContent;
        }
        catch { return false; }
    }

    private static async Task<IResult> FixtureHttpRequest(HttpContext ctx, string service, string connectionString,
        byte[] hmacKey, HttpClient effect, Uri effectUri, string effectToken)
    {
        if (service is not (ReadService or WriteService)) return HttpError(404, "not_found");
        if (!ctx.Request.Headers.TryGetValue("X-API-Key", out var rawKey) || rawKey.Count != 1 ||
            !FixtureKeyPattern().IsMatch(rawKey.ToString())) return HttpError(401, "unauthenticated");
        var (payload, bodyError) = await ReadFixtureBody(ctx);
        if (bodyError is { } bad) return HttpError(bad, "invalid");
        var p = payload!;
        bool write = service == WriteService;
        string? idem = null, fingerprint = null, ticket = null;
        if (write)
        {
            if (!ctx.Request.Headers.TryGetValue("Idempotency-Key", out var rawIdem) || rawIdem.Count != 1 ||
                !HttpIdemPattern().IsMatch(rawIdem.ToString())) return HttpError(400, "invalid");
            idem = DigestHmac(hmacKey, "idem", rawIdem.ToString());
            fingerprint = DigestHmac(hmacKey, "fingerprint", p["subject"], p["branch"], p["device"], p["purpose"], p["value"]);
            ticket = DigestHmac(hmacKey, "ticket", Convert.ToHexStringLower(RandomNumberGenerator.GetBytes(32)));
        }

        var operation = "kra:" + service;
        DispatchResult dispatch;
        try
        {
            dispatch = await DispatchCommitted(connectionString,
                [DigestHmac(hmacKey, "credential", rawKey.ToString()), operation,
                 DigestHmac(hmacKey, "context", p["subject"], p["branch"], p["device"]),
                 DigestHmac(hmacKey, "purpose", p["purpose"]), idem, fingerprint, ticket]);
        }
        catch { return HttpError(503, "unavailable"); }

        switch (dispatch.decision)
        {
            case "unauthenticated": return HttpError(401, "unauthenticated");
            case "denied": return HttpError(403, "denied");
            case "rate-limited":
                ctx.Response.Headers.RetryAfter = "60";
                return HttpError(429, "rate_limited");
            case "conflict": return HttpError(409, "conflict");
            case "pending":
            case "unknown":
            case "reconciled-not-applied": return HttpError(409, "outcome_unresolved");
            case "invalid-idempotency": return HttpError(400, "invalid");
            case "completed":
            case "reconciled-applied":
                return write ? Success("fixture_replayed") : HttpError(503, "unavailable");
            case "authorized":
                if (write) return HttpError(503, "unavailable");
                return await SimulatedEffect(effect, effectUri, effectToken, false)
                    ? Success("fixture_read") : HttpError(502, "outcome_unknown");
            case "reserved":
                if (!write || dispatch.tenant is null) return HttpError(503, "unavailable");
                bool delivered = await SimulatedEffect(effect, effectUri, effectToken, true);
                bool completed = delivered && p["value"] != "fixture-uncertain";
                try
                {
                    if (!await FinishCommitted(connectionString,
                            [dispatch.tenant, operation, idem, ticket, completed ? "completed" : "unknown"]))
                        return HttpError(503, "unavailable");
                }
                catch { return HttpError(503, "unavailable"); }
                return completed ? Success("fixture_completed") : HttpError(502, "outcome_unknown");
            default: return HttpError(503, "unavailable");
        }
    }
}
