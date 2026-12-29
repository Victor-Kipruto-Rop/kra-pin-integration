<?php
declare(strict_types=1);

namespace KraPin\Fixture;

use KraPin\Offline\OfflineReview;

require_once __DIR__ . '/../offline/OfflineReview.php';

/** Test-only PostgreSQL fixture dispatcher. No HTTP route or provider transport. */
final class InvalidInput extends \RuntimeException {}
final class Unavailable extends \RuntimeException {}

final class ControlPlane
{
    public const MAX_LINE = 8192;
    private ?\PDO $connection = null;
    private const DECISIONS = [
        'unauthenticated','denied','invalid-idempotency','rate-limited','authorized',
        'reserved','conflict','pending','completed','unknown','reconciled-applied','reconciled-not-applied',
    ];

    private const DENIED = ['unauthenticated','denied','invalid-idempotency','rate-limited'];

    /** @param array<string,string|false> $env */
    public function __construct(private readonly array $env)
    {
        // libpq also honors inherited PG* variables. Refuse any such configuration,
        // including in direct constructor tests, rather than relying on precedence.
        foreach ([$env, getenv()] as $source) {
            foreach (array_keys($source) as $name) {
                if (str_starts_with((string)$name, 'PG')) throw new InvalidInput('Fixture configuration refused');
            }
        }
        if (($env['KRA_PHASE3_FIXTURE'] ?? null) !== '1'
            || ($env['KRA_PHASE3_HOST'] ?? null) !== '127.0.0.1'
            || ($env['KRA_PHASE3_DATABASE'] ?? null) !== 'kra_phase3_fixture'
            || ($env['KRA_PHASE3_USER'] ?? null) !== 'fixture_dispatch_login') {
            throw new InvalidInput('Fixture configuration refused');
        }
        $port = $env['KRA_PHASE3_PORT'] ?? null;
        $password = $env['KRA_PHASE3_PASSWORD'] ?? null;
        if (!is_string($port) || !preg_match('/^[1-9][0-9]{0,4}$/D', $port) || (int)$port > 65535
            || !is_string($password) || $password === '' || str_contains($password, "\0")
            || strlen($password) > 4096 || preg_match('//u', $password) !== 1) {
            throw new InvalidInput('Fixture configuration refused');
        }
    }

    public static function fromEnvironment(): self
    {
        $env = [];
        foreach (['KRA_PHASE3_FIXTURE','KRA_PHASE3_HOST','KRA_PHASE3_PORT','KRA_PHASE3_DATABASE','KRA_PHASE3_USER','KRA_PHASE3_PASSWORD'] as $name) {
            $env[$name] = getenv($name);
        }
        return new self($env);
    }

    private function connect(): \PDO
    {
        if ($this->connection !== null) return $this->connection;
        $port = $this->env['KRA_PHASE3_PORT'];
        // Only the validated decimal port is interpolated; all identifiers are fixed.
        // Credentials remain separate parameters, not part of the DSN.
        try {
            if (!class_exists(\PDO::class) || !in_array('pgsql', \PDO::getAvailableDrivers(), true)) {
                throw new Unavailable('Fixture driver unavailable');
            }
            $pdo = new \PDO(
                "pgsql:host=127.0.0.1;port={$port};dbname=kra_phase3_fixture;sslmode=disable;connect_timeout=5",
                'fixture_dispatch_login',
                $this->env['KRA_PHASE3_PASSWORD'],
                [\PDO::ATTR_ERRMODE=>\PDO::ERRMODE_EXCEPTION, \PDO::ATTR_EMULATE_PREPARES=>false,
                    \PDO::ATTR_DEFAULT_FETCH_MODE=>\PDO::FETCH_ASSOC]
            );
            // Explicit fixture-only timeouts. Never inherit arbitrary libpq options.
            $pdo->exec("SET statement_timeout = '5000ms'");
            $pdo->exec("SET lock_timeout = '3000ms'");
            // Validate effective connection identity before dispatch.
            $identity = $pdo->query('SELECT current_database() AS db, session_user AS role, inet_server_addr()::text AS host, inet_server_port() AS port')->fetch();
            if (!is_array($identity) || $identity['db'] !== 'kra_phase3_fixture' || $identity['role'] !== 'fixture_dispatch_login'
                || !in_array($identity['host'], ['127.0.0.1/32','127.0.0.1'], true)
                || (int)$identity['port'] !== (int)$port) {
                throw new Unavailable('Fixture identity mismatch');
            }
            $this->connection = $pdo;
            return $pdo;
        } catch (\Throwable) {
            // Do not propagate driver messages, DSNs, SQL parameters or credentials.
            throw new Unavailable('Fixture database unavailable');
        }
    }

    /** @return array<string,mixed> */
    public static function decodeInput(string $raw): array
    {
        if (strlen($raw) > self::MAX_LINE) throw new InvalidInput('Fixture input too long');
        try {
            $input = get_object_vars(OfflineReview::decode($raw));
        } catch (\Throwable) {
            throw new InvalidInput('Malformed fixture input');
        }
        $action = $input['action'] ?? null;
        if ($action === 'dispatch') {
            $fields = ['action','credential','operation','context','purpose','idem_key','fingerprint','ticket'];
            self::exact($input, $fields);
            foreach (['credential','context','purpose'] as $field) self::digest($input[$field]);
            $nulls = 0;
            foreach (['idem_key','fingerprint','ticket'] as $field) {
                if ($input[$field] === null) $nulls++;
                else self::digest($input[$field]);
            }
            if ($nulls !== 0 && $nulls !== 3) throw new InvalidInput('Mixed idempotency parameters');
        } elseif ($action === 'finish') {
            self::exact($input, ['action','tenant','operation','idem_key','ticket','state']);
            foreach (['tenant','idem_key','ticket'] as $field) self::digest($input[$field]);
            if (!in_array($input['state'], ['completed','unknown'], true)) throw new InvalidInput('Invalid outcome');
        } else {
            throw new InvalidInput('Unknown fixture action');
        }
        if (!is_string($input['operation']) || !preg_match('/^(kra|oscu):[a-z0-9-]{1,96}$/D', $input['operation'])) {
            throw new InvalidInput('Invalid operation');
        }
        return $input;
    }

    private static function exact(array $input, array $fields): void
    {
        if (count($input) !== count($fields) || array_diff(array_keys($input), $fields)) {
            throw new InvalidInput('Invalid fixture fields');
        }
    }

    private static function digest(mixed $value): void
    {
        if (!is_string($value) || !preg_match('/^[0-9a-f]{64}$/D', $value)) {
            throw new InvalidInput('Invalid digest');
        }
    }

    /** Validate both the decision and its tenant disclosure before commit. */
    public static function dispatchResult(mixed $row): array
    {
        if (!is_array($row) || !in_array($row['decision'] ?? null, self::DECISIONS, true)
            || !array_key_exists('tenant', $row)) {
            throw new Unavailable('Unexpected dispatch result');
        }
        $denied = in_array($row['decision'], self::DENIED, true);
        if (($row['tenant'] === null) !== $denied) throw new Unavailable('Unexpected dispatch tenant');
        if (!$denied && (!is_string($row['tenant']) || !preg_match('/^[0-9a-f]{64}$/D', $row['tenant']))) {
            throw new Unavailable('Unexpected dispatch tenant');
        }
        return ['decision'=>$row['decision'], 'tenant'=>$row['tenant']];
    }

    /** One parameterized, explicitly committed database operation per fixture input. */
    public function execute(string $raw): array
    {
        $input = self::decodeInput($raw);
        $pdo = $this->connect();
        try {
            if (!$pdo->beginTransaction()) throw new Unavailable('Could not begin fixture transaction');
            if ($input['action'] === 'dispatch') {
                $statement = $pdo->prepare(
                    'SELECT decision, tenant FROM kra_fixture.dispatch(
                      CAST(? AS kra_fixture.digest), CAST(? AS kra_fixture.operation),
                      CAST(? AS kra_fixture.digest), CAST(? AS kra_fixture.digest),
                      CAST(? AS kra_fixture.digest), CAST(? AS kra_fixture.digest), CAST(? AS kra_fixture.digest))'
                );
                $fields = ['credential','operation','context','purpose','idem_key','fingerprint','ticket'];
                self::bindExecute($statement, $input, $fields);
                $row = $statement->fetch();
                if ($statement->fetch() !== false) throw new Unavailable('Unexpected dispatch result');
                $result = self::dispatchResult($row);
                $statement->closeCursor();
                if (!$pdo->commit()) throw new Unavailable('Fixture commit unavailable');
                return $result;
            }
            $statement = $pdo->prepare(
                'SELECT kra_fixture.finish(CAST(? AS kra_fixture.digest), CAST(? AS kra_fixture.operation),
                    CAST(? AS kra_fixture.digest), CAST(? AS kra_fixture.digest), CAST(? AS text)) AS finished'
            );
            self::bindExecute($statement, $input, ['tenant','operation','idem_key','ticket','state']);
            $row = $statement->fetch();
            $finished = $row['finished'] ?? null;
            if ($statement->fetch() !== false || !in_array($finished, [true,false,'t','f','1','0',1,0], true)) {
                throw new Unavailable('Unexpected completion result');
            }
            $statement->closeCursor();
            if (!$pdo->commit()) throw new Unavailable('Fixture commit unavailable');
            return ['finished'=>in_array($finished, [true,'t','1',1], true)];
        } catch (\Throwable) {
            // Never retry dispatched/committed work; report unavailable even when commit outcome is ambiguous.
            try { if ($pdo->inTransaction()) $pdo->rollBack(); } catch (\Throwable) {}
            $this->connection = null;
            throw new Unavailable('Fixture database unavailable');
        }
    }

    private static function bindExecute(\PDOStatement $statement, array $input, array $fields): void
    {
        foreach ($fields as $index=>$field) {
            $value = $input[$field];
            $statement->bindValue($index + 1, $value, $value === null ? \PDO::PARAM_NULL : \PDO::PARAM_STR);
        }
        $statement->execute();
    }
}
