using System.Globalization;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace KraProxy.OfflineReview;

// Test-only documentation-derived fixture oracle. Not referenced by the web
// project, no network API, credentials, or live subject association.
internal sealed class OfflineReview
{
    internal const string Version = "2026-12-28.fixture.1";
    private const int MaximumBytes = 65_536;
    private static readonly UTF8Encoding StrictUtf8 = new(false, true);
    private static readonly Dictionary<string, string> Reviewed = new(StringComparer.Ordinal)
    {
        ["fetch-taxpayer-obligations"] = "obligation-list",
        ["know-kra-tax-service-office"] = "station",
        ["excise-license-checker-by-pin"] = "excise-list"
    };
    private readonly Dictionary<string, JsonElement> _services = new(StringComparer.Ordinal);

    private sealed class InvalidFixture : Exception;

    internal OfflineReview(byte[] registry)
    {
        var root = Decode(registry);
        if (root.GetProperty("version").GetString() != Version) throw new InvalidFixture();
        foreach (var service in root.GetProperty("services").EnumerateArray())
        {
            var key = service.GetProperty("id").GetString() ?? throw new InvalidFixture();
            if (service.GetProperty("live_enabled").ValueKind != JsonValueKind.False || !_services.TryAdd(key, service))
                throw new InvalidFixture();
            var testable = service.GetProperty("review_status").GetString() == "example_shape_testable";
            if (testable != Reviewed.ContainsKey(key)) throw new InvalidFixture();
            if (testable)
            {
                if (service.GetProperty("projection").GetString() != Reviewed[key]) throw new InvalidFixture();
                CheckSchema(service.GetProperty("request"));
                CheckSchema(service.GetProperty("response"));
                if (service.TryGetProperty("negative_response", out var negative)) CheckSchema(negative);
            }
        }
        if (_services.Count != 22 || Reviewed.Keys.Any(k => !_services.ContainsKey(k))) throw new InvalidFixture();
    }

    private static JsonElement Decode(byte[] bytes)
    {
        if (bytes.Length is 0 or > MaximumBytes) throw new InvalidFixture();
        try
        {
            // Explicit UTF8 validation prevents replacement decoding. JsonDocument
            // alone accepts duplicate object members: recurse over decoded names.
            _ = StrictUtf8.GetCharCount(bytes);
            using var document = JsonDocument.Parse(bytes, new JsonDocumentOptions { MaxDepth = 64 });
            var root = document.RootElement;
            if (root.ValueKind != JsonValueKind.Object) throw new InvalidFixture();
            CheckMembers(root);
            return root.Clone();
        }
        catch (Exception ex) when (ex is JsonException or DecoderFallbackException or InvalidOperationException)
        {
            throw new InvalidFixture();
        }
    }

    private static void CheckMembers(JsonElement value)
    {
        if (value.ValueKind == JsonValueKind.Object)
        {
            var names = new HashSet<string>(StringComparer.Ordinal);
            foreach (var member in value.EnumerateObject())
            {
                if (!names.Add(member.Name)) throw new InvalidFixture();
                CheckMembers(member.Value);
            }
        }
        else if (value.ValueKind == JsonValueKind.Array)
        {
            foreach (var child in value.EnumerateArray()) CheckMembers(child);
        }
        else if (value.ValueKind == JsonValueKind.String)
        {
            // Force escape decoding, including invalid unpaired surrogates.
            _ = value.GetString();
        }
    }

    private static bool Integer(JsonElement value, out int result)
    {
        result = default;
        return value.ValueKind == JsonValueKind.Number && value.TryGetInt32(out result) &&
            Regex.IsMatch(value.GetRawText(), @"\A-?(?:0|[1-9][0-9]*)\z", RegexOptions.CultureInvariant);
    }

    private static void CheckSchema(JsonElement schema)
    {
        if (schema.ValueKind == JsonValueKind.False) return;
        if (schema.ValueKind != JsonValueKind.Object) throw new InvalidFixture();
        var kind = schema.GetProperty("type").GetString();
        string[] allowed = kind switch
        {
            "object" => ["type", "properties", "required", "additionalProperties"],
            "array" => ["type", "items", "maxItems"],
            "string" => ["type", "minLength", "maxLength", "pattern", "enum", "const"],
            _ => throw new InvalidFixture()
        };
        if (schema.EnumerateObject().Any(p => !allowed.Contains(p.Name, StringComparer.Ordinal))) throw new InvalidFixture();
        if (kind == "object")
        {
            var props = schema.GetProperty("properties");
            var required = schema.GetProperty("required");
            if (props.ValueKind != JsonValueKind.Object || required.ValueKind != JsonValueKind.Array ||
                schema.GetProperty("additionalProperties").ValueKind != JsonValueKind.False) throw new InvalidFixture();
            var names = new HashSet<string>(StringComparer.Ordinal);
            foreach (var req in required.EnumerateArray())
            {
                if (req.ValueKind != JsonValueKind.String || !names.Add(req.GetString()!) ||
                    !props.TryGetProperty(req.GetString()!, out _)) throw new InvalidFixture();
            }
            foreach (var prop in props.EnumerateObject()) CheckSchema(prop.Value);
        }
        else if (kind == "array")
        {
            if (!Integer(schema.GetProperty("maxItems"), out var count) || count < 0) throw new InvalidFixture();
            CheckSchema(schema.GetProperty("items"));
        }
        else
        {
            foreach (var field in new[] { "minLength", "maxLength" })
                if (schema.TryGetProperty(field, out var limit) && (!Integer(limit, out var length) || length < 0))
                    throw new InvalidFixture();
            if (schema.TryGetProperty("pattern", out var pattern))
                _ = new Regex(pattern.GetString()!, RegexOptions.CultureInvariant, TimeSpan.FromSeconds(1));
            if (schema.TryGetProperty("enum", out var values) &&
                (values.ValueKind != JsonValueKind.Array || values.EnumerateArray().Any(v => v.ValueKind != JsonValueKind.String)))
                throw new InvalidFixture();
            if (schema.TryGetProperty("const", out var constant) && constant.ValueKind != JsonValueKind.String)
                throw new InvalidFixture();
        }
    }

    private static bool Matches(JsonElement value, JsonElement schema)
    {
        if (schema.ValueKind == JsonValueKind.False) return false;
        switch (schema.GetProperty("type").GetString())
        {
            case "object":
            {
                if (value.ValueKind != JsonValueKind.Object) return false;
                var props = schema.GetProperty("properties");
                return schema.GetProperty("required").EnumerateArray().All(r => value.TryGetProperty(r.GetString()!, out _)) &&
                       value.EnumerateObject().All(p => props.TryGetProperty(p.Name, out var propertySchema) && Matches(p.Value, propertySchema));
            }
            case "array":
                return value.ValueKind == JsonValueKind.Array &&
                       value.GetArrayLength() <= schema.GetProperty("maxItems").GetInt32() &&
                       value.EnumerateArray().All(v => Matches(v, schema.GetProperty("items")));
            case "string":
            {
                if (value.ValueKind != JsonValueKind.String) return false;
                var str = value.GetString()!;
                var runes = str.EnumerateRunes().ToArray();
                if (string.IsNullOrWhiteSpace(str) || runes.Any(r => r.Value < 32 || r.Value is >= 127 and <= 159) ||
                    runes.Length < (schema.TryGetProperty("minLength", out var min) ? min.GetInt32() : 0) ||
                    runes.Length > (schema.TryGetProperty("maxLength", out var max) ? max.GetInt32() : MaximumBytes))
                    return false;
                if (schema.TryGetProperty("pattern", out var pattern) &&
                    !Regex.IsMatch(str, @"\A(?:" + pattern.GetString() + @")\z", RegexOptions.CultureInvariant, TimeSpan.FromSeconds(1)))
                    return false;
                if (schema.TryGetProperty("enum", out var values) && !values.EnumerateArray().Any(v => v.GetString() == str)) return false;
                return !schema.TryGetProperty("const", out var constant) || constant.GetString() == str;
            }
            default: return false;
        }
    }

    private static JsonElement Result(string outcome, object? data = null)
        => data is null
            ? JsonSerializer.SerializeToElement(new { outcome, synthetic = true })
            : JsonSerializer.SerializeToElement(new { outcome, synthetic = true, data });

    internal JsonElement Evaluate(string serviceId, byte[] request, JsonElement httpStatus, byte[] response)
    {
        // Unreviewed/unknown stays blocked even for malformed bytes.
        if (!Reviewed.TryGetValue(serviceId, out var projection) || !_services.TryGetValue(serviceId, out var service))
            return Result("contract_unreviewed");
        JsonElement req;
        try
        {
            req = Decode(request);
            if (!Matches(req, service.GetProperty("request"))) throw new InvalidFixture();
        }
        catch (Exception ex) when (ex is InvalidFixture or RegexMatchTimeoutException)
        {
            return Result("invalid_request");
        }
        try
        {
            if (!Integer(httpStatus, out var status) || status != 200)
                throw new InvalidFixture();
            var body = Decode(response);
            if (service.TryGetProperty("negative_response", out var negative) && Matches(body, negative))
                return Result("documented_negative_example");
            if (!Matches(body, service.GetProperty("response"))) throw new InvalidFixture();
            object data;
            switch (projection)
            {
                case "obligation-list":
                {
                    var items = body.GetProperty("ObligationsList").EnumerateArray().ToArray();
                    Unique(items, "obligationId");
                    data = new
                    {
                        obligations = items.Select(i => new
                        {
                            id = i.GetProperty("obligationId").GetString(),
                            name = i.GetProperty("obligationName").GetString(),
                            type = i.GetProperty("obligationType").GetString()
                        }).ToArray(),
                        subject_echo_verified = false
                    };
                    break;
                }
                case "station":
                {
                    var station = body.GetProperty("STATIONDATA");
                    if (station.GetProperty("kraPin").GetString() != req.GetProperty("kraPin").GetString()) throw new InvalidFixture();
                    data = new { station_name = station.GetProperty("stationName").GetString(), subject_echo_verified = true };
                    break;
                }
                case "excise-list":
                {
                    if (body.GetProperty("PIN_Details").GetProperty("PINNo").GetString() != req.GetProperty("PINNo").GetString())
                        throw new InvalidFixture();
                    var items = body.GetProperty("ExciseLicenceDetails").EnumerateArray().ToArray();
                    Unique(items, "ExciseLicenceNo");
                    data = new
                    {
                        licence_records = items.Select(i =>
                        {
                            if (!DateOnly.TryParseExact(i.GetProperty("DateOfIssue").GetString(),
                                    "dd/MM/yyyy", CultureInfo.InvariantCulture, DateTimeStyles.None, out var date))
                                throw new InvalidFixture();
                            return new
                            {
                                class_of_goods = i.GetProperty("ClassOfGoods").GetString(),
                                issue_date = date.ToString("yyyy-MM-dd", CultureInfo.InvariantCulture),
                                small_brewer = i.GetProperty("isSmallBrewer").GetString() == "Y"
                            };
                        }).ToArray(),
                        subject_echo_verified = true
                    };
                    break;
                }
                default: throw new InvalidFixture();
            }
            return Result("documented_positive_example", data);
        }
        catch (Exception ex) when (ex is InvalidFixture or RegexMatchTimeoutException)
        {
            return Result("unrecognized_response");
        }
    }

    private static void Unique(JsonElement[] items, string field)
    {
        if (items.Select(i => i.GetProperty(field).GetString()).Distinct(StringComparer.Ordinal).Count() != items.Length)
            throw new InvalidFixture();
    }
}
