using System.Globalization;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using Npgsql;
using NpgsqlTypes;

// Disposable synthetic fixture adapter only. This project is excluded from the
// HTTP server and has no provider transport, route or effect implementation.
return args.Length == 0 ? await FixtureCli.Run() :
    args is ["--http"] ? await FixtureCli.RunHttp() : 2;

internal static partial class FixtureCli
{
    private const int MaxLineBytes = 8192;
    private static readonly UTF8Encoding StrictUtf8 = new(false, true);
    private static readonly string[] DispatchKeys =
        ["action", "credential", "operation", "context", "purpose", "idem_key", "fingerprint", "ticket"];
    private static readonly string[] FinishKeys =
        ["action", "tenant", "operation", "idem_key", "ticket", "state"];
    private static readonly HashSet<string> DispatchDecisions = new(StringComparer.Ordinal)
    {
        "unauthenticated", "denied", "invalid-idempotency", "rate-limited", "authorized", "reserved",
        "conflict", "pending", "completed", "unknown", "reconciled-applied", "reconciled-not-applied"
    };
    private static readonly HashSet<string> DeniedWithoutTenant = new(StringComparer.Ordinal)
        { "unauthenticated", "denied", "invalid-idempotency", "rate-limited" };

    [GeneratedRegex(@"\A[0-9a-f]{64}\z", RegexOptions.CultureInvariant)]
    private static partial Regex DigestPattern();
    [GeneratedRegex(@"\A(?:kra|oscu):[a-z0-9-]{1,96}\z", RegexOptions.CultureInvariant)]
    private static partial Regex OperationPattern();

    internal static async Task<int> Run()
    {
        string connectionString;
        try { connectionString = ConnectionString(); }
        catch
        {
            Emit(new { error = "invalid" });
            return 2;
        }

        using var input = Console.OpenStandardInput();
        using var line = new MemoryStream(MaxLineBytes);
        var buffer = new byte[4096];
        var overflow = false;
        while (true)
        {
            int count;
            try { count = await input.ReadAsync(buffer); }
            catch
            {
                Emit(new { error = "invalid" });
                return 2;
            }
            if (count == 0) break;
            for (var i = 0; i < count; i++)
            {
                if (buffer[i] == (byte)'\n')
                {
                    await ProcessLine(connectionString, line, overflow);
                    line.SetLength(0);
                    overflow = false;
                }
                else if (!overflow)
                {
                    if (line.Length >= MaxLineBytes) overflow = true;
                    else line.WriteByte(buffer[i]);
                }
            }
        }
        if (overflow || line.Length != 0) Emit(new { error = "invalid" });
        return 0;
    }

    private static void Emit(object result) => Console.WriteLine(JsonSerializer.Serialize(result));

    private static string ConnectionString()
    {
        string? Read(string name) => Environment.GetEnvironmentVariable("KRA_PHASE3_" + name);
        if (Environment.GetEnvironmentVariables().Keys.Cast<string>()
            .Any(k => k.StartsWith("PG", StringComparison.OrdinalIgnoreCase)))
            throw new InvalidDataException();
        if (Read("FIXTURE") != "1" || Read("HOST") != "127.0.0.1" ||
            Read("DATABASE") != "kra_phase3_fixture" || Read("USER") != "fixture_dispatch_login")
            throw new InvalidDataException();
        var rawPort = Read("PORT");
        if (string.IsNullOrEmpty(rawPort) || rawPort.Length > 5 || rawPort[0] == '0' || rawPort.Any(c => c is < '0' or > '9') ||
            !int.TryParse(rawPort, NumberStyles.None, CultureInfo.InvariantCulture, out var port) || port is < 1 or > 65_535)
            throw new InvalidDataException();
        var password = Read("PASSWORD");
        if (string.IsNullOrEmpty(password) || StrictUtf8.GetByteCount(password) > 4096 || password.Contains('\0'))
            throw new InvalidDataException();

        // Driver-owned builder safely quotes opaque password; never read a DSN.
        // The only allowed connection is disposable synthetic loopback PostgreSQL.
        return new NpgsqlConnectionStringBuilder
        {
            Host = "127.0.0.1", Port = port, Database = "kra_phase3_fixture",
            Username = "fixture_dispatch_login", Password = password,
            SslMode = SslMode.Disable, Pooling = false, Timeout = 5, CommandTimeout = 10,
            IncludeErrorDetail = false, PersistSecurityInfo = false
        }.ConnectionString;
    }

    private static async Task ProcessLine(string connectionString, MemoryStream line, bool overflow)
    {
        FixtureInput request;
        try
        {
            if (overflow || line.Length == 0) throw new InvalidDataException();
            var bytes = line.ToArray();
            _ = StrictUtf8.GetCharCount(bytes);
            using var doc = JsonDocument.Parse(bytes, new JsonDocumentOptions { MaxDepth = 4 });
            request = Parse(doc.RootElement);
        }
        catch
        {
            Emit(new { error = "invalid" });
            return;
        }

        try
        {
            object result = request.Action == "dispatch"
                ? await DispatchCommitted(connectionString, request.Values)
                : new { finished = await FinishCommitted(connectionString, request.Values) };
            Emit(result);
        }
        catch
        {
            // No driver diagnostics, command values, paths or secrets on stdout/stderr.
            // Unknown write results are never authorized, retried or inferred.
            Emit(new { error = "unavailable" });
        }
    }

    private sealed record FixtureInput(string Action, string?[] Values);

    private static FixtureInput Parse(JsonElement root)
    {
        if (root.ValueKind != JsonValueKind.Object) throw new InvalidDataException();
        var fields = new Dictionary<string, JsonElement>(StringComparer.Ordinal);
        foreach (var property in root.EnumerateObject())
            if (!fields.TryAdd(property.Name, property.Value)) throw new InvalidDataException();

        string Text(string key)
            => fields.TryGetValue(key, out var value) && value.ValueKind == JsonValueKind.String
                ? value.GetString()! : throw new InvalidDataException();
        string Digest(string key)
        {
            var value = Text(key);
            return DigestPattern().IsMatch(value) ? value : throw new InvalidDataException();
        }
        string? OptionalDigest(string key)
            => fields[key].ValueKind == JsonValueKind.Null ? null : Digest(key);
        string Operation()
        {
            var value = Text("operation");
            return OperationPattern().IsMatch(value) ? value : throw new InvalidDataException();
        }
        void ExactKeys(string[] expected)
        {
            if (fields.Count != expected.Length || expected.Any(key => !fields.ContainsKey(key)))
                throw new InvalidDataException();
        }

        var action = Text("action");
        if (action == "dispatch")
        {
            ExactKeys(DispatchKeys);
            var idempotency = OptionalDigest("idem_key");
            var fingerprint = OptionalDigest("fingerprint");
            var ticket = OptionalDigest("ticket");
            if ((idempotency is null) != (fingerprint is null) || (idempotency is null) != (ticket is null))
                throw new InvalidDataException();
            return new FixtureInput(action, [Digest("credential"), Operation(), Digest("context"),
                Digest("purpose"), idempotency, fingerprint, ticket]);
        }
        if (action == "finish")
        {
            ExactKeys(FinishKeys);
            var state = Text("state");
            if (state is not ("completed" or "unknown")) throw new InvalidDataException();
            return new FixtureInput(action, [Digest("tenant"), Operation(), Digest("idem_key"), Digest("ticket"), state]);
        }
        throw new InvalidDataException();
    }

    private static async Task VerifyConnection(NpgsqlConnection connection, NpgsqlTransaction transaction, int port)
    {
        await using var command = new NpgsqlCommand(
            "SELECT current_database()::text, current_user::text, session_user::text, host(inet_server_addr()), inet_server_port()",
            connection, transaction);
        await using var reader = await command.ExecuteReaderAsync();
        if (!await reader.ReadAsync() || reader.FieldCount != 5 ||
            reader.GetString(0) != "kra_phase3_fixture" || reader.GetString(1) != "fixture_dispatch_login" ||
            reader.GetString(2) != "fixture_dispatch_login" || reader.GetString(3) != "127.0.0.1" ||
            reader.GetInt32(4) != port || await reader.ReadAsync() || await reader.NextResultAsync())
            throw new InvalidDataException();
    }

    private static NpgsqlCommand Command(NpgsqlConnection connection, NpgsqlTransaction transaction, string sql, string?[] values)
    {
        var command = new NpgsqlCommand(sql, connection, transaction);
        foreach (var value in values)
            command.Parameters.Add(new NpgsqlParameter { NpgsqlDbType = NpgsqlDbType.Text, Value = (object?)value ?? DBNull.Value });
        return command;
    }

    private sealed record DispatchResult(string decision, string? tenant);

    private static async Task<T> Committed<T>(string connectionString, Func<NpgsqlConnection, NpgsqlTransaction, Task<T>> operation)
    {
        await using var connection = new NpgsqlConnection(connectionString);
        await connection.OpenAsync();
        await using var transaction = await connection.BeginTransactionAsync(System.Data.IsolationLevel.ReadCommitted);
        await VerifyConnection(connection, transaction, new NpgsqlConnectionStringBuilder(connectionString).Port);
        var result = await operation(connection, transaction);
        await transaction.CommitAsync();
        return result;
    }

    private static Task<DispatchResult> DispatchCommitted(string connectionString, string?[] values)
        => Committed(connectionString, (connection, transaction) => Dispatch(connection, transaction, values));

    private static Task<bool> FinishCommitted(string connectionString, string?[] values)
        => Committed(connectionString, (connection, transaction) => Finish(connection, transaction, values));

    private static async Task<DispatchResult> Dispatch(NpgsqlConnection connection, NpgsqlTransaction transaction, string?[] values)
    {
        await using var command = Command(connection, transaction,
            """
            SELECT decision, tenant::text FROM kra_fixture.dispatch(
                $1::kra_fixture.digest, $2::kra_fixture.operation,
                $3::kra_fixture.digest, $4::kra_fixture.digest,
                $5::kra_fixture.digest, $6::kra_fixture.digest, $7::kra_fixture.digest)
            """, values);
        await using var reader = await command.ExecuteReaderAsync();
        if (!await reader.ReadAsync() || reader.FieldCount != 2 || reader.IsDBNull(0))
            throw new InvalidDataException();
        var decision = reader.GetString(0);
        string? tenant = reader.IsDBNull(1) ? null : reader.GetString(1);
        if (!DispatchDecisions.Contains(decision) ||
            (tenant is null && !DeniedWithoutTenant.Contains(decision)) ||
            (tenant is not null && (DeniedWithoutTenant.Contains(decision) || !DigestPattern().IsMatch(tenant))) ||
            await reader.ReadAsync() || await reader.NextResultAsync())
            throw new InvalidDataException();
        return new DispatchResult(decision, tenant);
    }

    private static async Task<bool> Finish(NpgsqlConnection connection, NpgsqlTransaction transaction, string?[] values)
    {
        await using var command = Command(connection, transaction,
            """
            SELECT kra_fixture.finish($1::kra_fixture.digest, $2::kra_fixture.operation,
                $3::kra_fixture.digest, $4::kra_fixture.digest, $5::text)
            """, values);
        await using var reader = await command.ExecuteReaderAsync();
        if (!await reader.ReadAsync() || reader.FieldCount != 1 || reader.IsDBNull(0))
            throw new InvalidDataException();
        var finished = reader.GetBoolean(0);
        if (await reader.ReadAsync() || await reader.NextResultAsync())
            throw new InvalidDataException();
        return finished;
    }
}
