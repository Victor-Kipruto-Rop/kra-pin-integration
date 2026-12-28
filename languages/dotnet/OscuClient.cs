using System.Collections.ObjectModel;
using System.Globalization;
using System.Text.RegularExpressions;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace KraProxy.Oscu;

/// <summary>Stable source-inventory metadata; no endpoint has been verified live.</summary>
public sealed record OscuOperation(
    [property: JsonPropertyName("id")] string Id,
    [property: JsonPropertyName("method")] string Method,
    [property: JsonPropertyName("path")] string Path,
    [property: JsonPropertyName("headers")] string[] Headers,
    [property: JsonPropertyName("mutates")] bool Mutates);

public sealed record OscuFixtureRequest(
    string Url, string Method, IReadOnlyDictionary<string, string> Headers, string? Body);

/// <summary>A queued synthetic response, or a simulated transport failure.</summary>
public sealed record OscuFixtureResponse(int Status, string? Body, bool TransportFailure = false);

/// <summary>
/// In-memory fixture transport only. There is no socket, HttpClient, URL input,
/// callback, or pluggable live transport. Never enter real credentials or records.
/// </summary>
public sealed class OscuFixtureTransport
{
    private readonly Queue<OscuFixtureResponse> _responses;
    private readonly List<OscuFixtureRequest> _requests = [];
    public OscuFixtureTransport(IEnumerable<OscuFixtureResponse> responses)
    {
        _responses = new Queue<OscuFixtureResponse>(responses);
    }

    public IReadOnlyList<OscuFixtureRequest> Requests => _requests.AsReadOnly();

    internal OscuFixtureResponse Send(OscuFixtureRequest request)
    {
        _requests.Add(request);
        if (!_responses.TryDequeue(out var fixture) || fixture.TransportFailure)
            throw new IOException("Synthetic OSCU transport unavailable.");
        return fixture;
    }
}

public sealed class OscuException(string code, string message, bool outcomeUnknown = false) : Exception(message)
{
    public string Code { get; } = code;
    public bool OutcomeUnknown { get; } = outcomeUnknown;
}

/// <summary>
/// Direct OSCU SDK for offline synthetic transport acceptance. It is not
/// registered in the web service and cannot contact KRA.
/// </summary>
public sealed class DirectOscuClient
{
    private const string TokenUrl = "https://sbx.kra.go.ke/v1/token/generate?grant_type=client_credentials";
    private const string ApiBase = "https://sbx.kra.go.ke/etims-oscu/api/v1";
    private const int MaxBodyBytes = 65536;
    private const int MaxTokenBodyBytes = 16384;
    private static readonly UTF8Encoding StrictUtf8 = new(false, true);
    private static readonly string[] FullContext = ["tin", "bhfId", "cmcKey", "apigee_app_id"];
    private readonly Dictionary<string, OscuOperation> _operations;
    private readonly OscuFixtureTransport _transport;
    private readonly string _consumerKey;
    private readonly string _consumerSecret;
    private readonly string _appId;

    private sealed record Manifest(
        [property: JsonPropertyName("base_url")] string BaseUrl,
        [property: JsonPropertyName("operations")] OscuOperation[] Operations);

    public DirectOscuClient(string consumerKey, string consumerSecret, string appId, OscuFixtureTransport transport)
    {
        RequireHeader(consumerKey, nameof(consumerKey));
        RequireHeader(consumerSecret, nameof(consumerSecret));
        RequireHeader(appId, nameof(appId));
        if (consumerKey.Contains(':')) throw new ArgumentException("Invalid synthetic consumer key.");
        _transport = transport ?? throw new ArgumentNullException(nameof(transport));
        _consumerKey = consumerKey;
        _consumerSecret = consumerSecret;
        _appId = appId;

        // Embedded source inventory; no externally supplied path or host.
        using var resource = typeof(DirectOscuClient).Assembly.GetManifestResourceStream("KraProxy.Oscu.etims_oscu_endpoints.json")
            ?? throw new InvalidOperationException("Missing OSCU fixture inventory.");
        var manifest = JsonSerializer.Deserialize<Manifest>(resource)
            ?? throw new InvalidOperationException("Invalid OSCU fixture inventory.");
        if (manifest.BaseUrl != ApiBase || manifest.Operations.Length != 23)
            throw new InvalidOperationException("Unexpected OSCU fixture inventory.");
        _operations = new Dictionary<string, OscuOperation>(StringComparer.Ordinal);
        foreach (var operation in manifest.Operations)
        {
            string[] required = operation.Id == "oscu-initialization" ? ["apigee_app_id"] : FullContext;
            if (operation.Method != "POST" || !operation.Path.StartsWith('/') ||
                operation.Path.StartsWith("//", StringComparison.Ordinal) ||
                operation.Path.Contains('?') || operation.Path.Contains('#') ||
                operation.Path.Contains("..", StringComparison.Ordinal) ||
                operation.Path.Contains('\\') ||
                !operation.Headers.SequenceEqual(required) ||
                !_operations.TryAdd(operation.Id, operation))
                throw new InvalidOperationException("Invalid OSCU operation inventory.");
        }
    }

    public int OperationCount => _operations.Count;

    private static void RequireHeader(string? value, string name)
    {
        if (string.IsNullOrWhiteSpace(value) || value.Length > 4096 ||
            value.Any(c => c is < ' ' or > '~'))
            throw new ArgumentException($"Invalid or missing synthetic OSCU context: {name}");
    }

    private static IReadOnlyDictionary<string, string> Snapshot(Dictionary<string, string> headers)
        => new ReadOnlyDictionary<string, string>(new Dictionary<string, string>(headers, StringComparer.Ordinal));

    // Limit the fixture to a syntactically valid bearer credential, not arbitrary
    // printable header values. The bound and expiry syntax are local safeguards,
    // not independently certified provider response semantics.
    private static bool IsBearerToken(string value)
        => value.Length is >= 1 and <= 4096 &&
           Regex.IsMatch(value, @"\A[A-Za-z0-9._~+/\-]+=*\z", RegexOptions.CultureInvariant);

    private static bool ValidExpiry(JsonElement expiry)
    {
        var raw = expiry.ValueKind switch
        {
            JsonValueKind.Number => expiry.GetRawText(),
            JsonValueKind.String => expiry.GetString(),
            _ => null
        };
        return raw is not null && Regex.IsMatch(raw, @"\A[1-9][0-9]{0,4}\z", RegexOptions.CultureInvariant) &&
               int.TryParse(raw, NumberStyles.None, CultureInfo.InvariantCulture, out var seconds) &&
               seconds is >= 1 and <= 86400;
    }

    private static void RequireUniqueJsonKeys(JsonElement element)
    {
        if (element.ValueKind == JsonValueKind.Object)
        {
            var keys = new HashSet<string>(StringComparer.Ordinal);
            foreach (var property in element.EnumerateObject())
            {
                if (!keys.Add(property.Name)) throw new JsonException();
                RequireUniqueJsonKeys(property.Value);
            }
        }
        else if (element.ValueKind == JsonValueKind.Array)
            foreach (var child in element.EnumerateArray()) RequireUniqueJsonKeys(child);
    }

    private string GetAccessToken()
    {
        try
        {
            var basic = Convert.ToBase64String(Encoding.UTF8.GetBytes($"{_consumerKey}:{_consumerSecret}"));
            var response = _transport.Send(new OscuFixtureRequest(TokenUrl, "GET",
                Snapshot(new Dictionary<string, string>
                {
                    ["Authorization"] = "Basic " + basic,
                    ["Accept"] = "application/json"
                }), null));
            if (response.Status != 200 || string.IsNullOrWhiteSpace(response.Body) ||
                StrictUtf8.GetByteCount(response.Body) > MaxTokenBodyBytes)
                throw new JsonException();
            using var document = JsonDocument.Parse(response.Body, new JsonDocumentOptions { MaxDepth = 32 });
            var root = document.RootElement;
            RequireUniqueJsonKeys(root);
            if (root.ValueKind != JsonValueKind.Object ||
                !root.TryGetProperty("access_token", out var token) || token.ValueKind != JsonValueKind.String ||
                !root.TryGetProperty("expires_in", out var expiry) || !ValidExpiry(expiry))
                throw new JsonException();
            var value = token.GetString()!;
            if (!IsBearerToken(value)) throw new JsonException();
            // No token cache: each explicit invocation starts with a fresh
            // scripted auth response. No live OAuth/refresh guarantee exists.
            return value;
        }
        catch
        {
            // No operation was dispatched; never imply an unknown write here.
            throw new OscuException("oscu_auth_failed", "The synthetic OSCU token response was rejected.");
        }
    }

    public JsonElement Invoke(string operationId, JsonElement payload,
        IReadOnlyDictionary<string, string>? tenantContext = null, bool confirmMutation = false)
    {
        if (!_operations.TryGetValue(operationId, out var operation))
            throw new ArgumentException("Unknown OSCU operation ID.");
        if (payload.ValueKind != JsonValueKind.Object) throw new ArgumentException("payload must be a JSON object.");
        var body = payload.GetRawText();
        if (Encoding.UTF8.GetByteCount(body) > MaxBodyBytes)
            throw new ArgumentException("payload exceeds 64 KiB.");
        if (operation.Mutates && !confirmMutation)
            throw new ArgumentException("Explicit simulated mutation confirmation is required.");

        var headers = new Dictionary<string, string>(StringComparer.Ordinal)
        {
            ["apigee_app_id"] = _appId,
            ["Accept"] = "application/json",
            ["Content-Type"] = "application/json"
        };
        foreach (var name in operation.Headers)
        {
            if (name == "apigee_app_id") continue;
            string? value = null;
            tenantContext?.TryGetValue(name, out value);
            RequireHeader(value, name);
            headers[name] = value!;
        }
        // No token or request transport exists beyond this scripted in-memory queue.
        headers["Authorization"] = "Bearer " + GetAccessToken();

        OscuFixtureResponse response;
        try
        {
            response = _transport.Send(new OscuFixtureRequest(
                ApiBase + operation.Path, operation.Method, Snapshot(headers), body));
        }
        catch
        {
            throw Failure(operation, "oscu_upstream_unreachable", "Synthetic OSCU transport failed.");
        }
        if (response.Status is < 200 or >= 300)
            throw Failure(operation, "oscu_request_rejected", "Synthetic OSCU request rejected.");
        if (string.IsNullOrWhiteSpace(response.Body) || Encoding.UTF8.GetByteCount(response.Body) > MaxBodyBytes)
            throw Failure(operation, "oscu_invalid_response", "Synthetic OSCU response invalid.");
        try
        {
            using var parsed = JsonDocument.Parse(response.Body, new JsonDocumentOptions { MaxDepth = 32 });
            // This offline fixture envelope does not assert any KRA response semantics.
            // Structured (object/array) only; scalar/null success is ambiguous.
            if (parsed.RootElement.ValueKind is not (JsonValueKind.Object or JsonValueKind.Array) ||
                (parsed.RootElement.ValueKind == JsonValueKind.Object && !parsed.RootElement.EnumerateObject().Any()) ||
                (parsed.RootElement.ValueKind == JsonValueKind.Array && parsed.RootElement.GetArrayLength() == 0))
                throw new JsonException();
            return parsed.RootElement.Clone();
        }
        catch (JsonException)
        {
            throw Failure(operation, "oscu_invalid_response", "Synthetic OSCU response invalid.");
        }
    }

    private static OscuException Failure(OscuOperation operation, string code, string message)
        => operation.Mutates
            ? new OscuException("oscu_outcome_unknown", "Synthetic OSCU write outcome unknown; reconcile before resubmitting.", true)
            : new OscuException(code, message);
}
