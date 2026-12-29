//! Disposable synthetic PG adapter CLI, never a production HTTP route.
//! Only dispatch and finish are callable. No other SQL or credentials are emitted.
#[path = "phase3_http/mod.rs"]
mod phase3_http;

use postgres::{Client, NoTls, config::SslMode};
use serde::de::{self, Deserialize, Deserializer, MapAccess, Visitor};
use serde_json::{Map, Value, json};
use std::{
    env, fmt,
    io::{self, BufRead, Write},
    time::Duration,
};

const MAX_LINE: usize = 8192;
type Failure = &'static str;

#[derive(PartialEq, Eq)]
struct FixtureConfig {
    port: u16,
    // Opaque credentials: no Debug or printing.
    password: String,
}
impl FixtureConfig {
    fn read_with(get: impl Fn(&str) -> Option<String>) -> Result<Self, Failure> {
        for (name, expected) in [
            ("KRA_PHASE3_FIXTURE", "1"),
            ("KRA_PHASE3_HOST", "127.0.0.1"),
            ("KRA_PHASE3_DATABASE", "kra_phase3_fixture"),
            ("KRA_PHASE3_USER", "fixture_dispatch_login"),
        ] {
            if get(name).as_deref() != Some(expected) {
                return Err("invalid");
            }
        }
        let raw_port = get("KRA_PHASE3_PORT").ok_or("invalid")?;
        if raw_port.is_empty() || !raw_port.bytes().all(|b| b.is_ascii_digit()) {
            return Err("invalid");
        }
        let port = raw_port
            .parse::<u16>()
            .ok()
            .filter(|p| *p != 0)
            .ok_or("invalid")?;
        if port.to_string() != raw_port {
            return Err("invalid");
        }
        let password = get("KRA_PHASE3_PASSWORD")
            .filter(|p| (1..=4096).contains(&p.len()) && !p.as_bytes().contains(&0))
            .ok_or("invalid")?;
        Ok(Self { port, password })
    }
    fn connect(&self) -> Result<Client, Failure> {
        let mut config = postgres::Config::new();
        config
            .host("127.0.0.1")
            .port(self.port)
            .dbname("kra_phase3_fixture")
            .user("fixture_dispatch_login")
            .password(&self.password)
            .ssl_mode(SslMode::Disable)
            .connect_timeout(Duration::from_secs(3))
            .options("-c statement_timeout=15000")
            .application_name("kra_phase3_rust_fixture");
        // Config is populated directly: no URI/DSN interpolation or fallback.
        config.connect(NoTls).map_err(|_| "unavailable")
    }
}

struct Object(Map<String, Value>);
impl<'de> Deserialize<'de> for Object {
    fn deserialize<D: Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
        struct ObjectVisitor;
        impl<'de> Visitor<'de> for ObjectVisitor {
            type Value = Object;
            fn expecting(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
                f.write_str("unique JSON object")
            }
            fn visit_map<A: MapAccess<'de>>(self, mut map: A) -> Result<Object, A::Error> {
                let mut out = Map::new();
                while let Some((key, value)) = map.next_entry::<String, Value>()? {
                    if out.insert(key, value).is_some() {
                        return Err(de::Error::custom("duplicate key"));
                    }
                }
                Ok(Object(out))
            }
        }
        d.deserialize_map(ObjectVisitor)
    }
}

fn digest(s: &str) -> bool {
    s.len() == 64
        && s.bytes()
            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}
fn operation(s: &str) -> bool {
    let Some((prefix, suffix)) = s.split_once(':') else {
        return false;
    };
    matches!(prefix, "kra" | "oscu")
        && (1..=96).contains(&suffix.len())
        && suffix
            .bytes()
            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-')
}

enum Request {
    Dispatch {
        credential: String,
        operation: String,
        context: String,
        purpose: String,
        idem_key: Option<String>,
        fingerprint: Option<String>,
        ticket: Option<String>,
    },
    Finish {
        tenant: String,
        operation: String,
        idem_key: String,
        ticket: String,
        state: String,
    },
}
fn exact(o: &Map<String, Value>, fields: &[&str]) -> bool {
    o.len() == fields.len() && fields.iter().all(|k| o.contains_key(*k))
}
fn string(
    o: &Map<String, Value>,
    name: &str,
    valid: impl Fn(&str) -> bool,
) -> Result<String, Failure> {
    o.get(name)
        .and_then(Value::as_str)
        .filter(|s| valid(s))
        .map(str::to_owned)
        .ok_or("invalid")
}
fn optional_digest(o: &Map<String, Value>, name: &str) -> Result<Option<String>, Failure> {
    if o.get(name) == Some(&Value::Null) {
        Ok(None)
    } else {
        string(o, name, digest).map(Some)
    }
}
fn parse(line: &[u8]) -> Result<Request, Failure> {
    let Object(o) = serde_json::from_slice(line).map_err(|_| "invalid")?;
    match o.get("action").and_then(Value::as_str) {
        Some("dispatch")
            if exact(
                &o,
                &[
                    "action",
                    "credential",
                    "operation",
                    "context",
                    "purpose",
                    "idem_key",
                    "fingerprint",
                    "ticket",
                ],
            ) =>
        {
            let idem_key = optional_digest(&o, "idem_key")?;
            let fingerprint = optional_digest(&o, "fingerprint")?;
            let ticket = optional_digest(&o, "ticket")?;
            if !(idem_key.is_none() && fingerprint.is_none() && ticket.is_none()
                || idem_key.is_some() && fingerprint.is_some() && ticket.is_some())
            {
                return Err("invalid");
            }
            Ok(Request::Dispatch {
                credential: string(&o, "credential", digest)?,
                operation: string(&o, "operation", operation)?,
                context: string(&o, "context", digest)?,
                purpose: string(&o, "purpose", digest)?,
                idem_key,
                fingerprint,
                ticket,
            })
        }
        Some("finish")
            if exact(
                &o,
                &[
                    "action",
                    "tenant",
                    "operation",
                    "idem_key",
                    "ticket",
                    "state",
                ],
            ) =>
        {
            Ok(Request::Finish {
                tenant: string(&o, "tenant", digest)?,
                operation: string(&o, "operation", operation)?,
                idem_key: string(&o, "idem_key", digest)?,
                ticket: string(&o, "ticket", digest)?,
                state: string(&o, "state", |s| matches!(s, "completed" | "unknown"))?,
            })
        }
        _ => Err("invalid"),
    }
}

const DISPATCH: &str = "SELECT decision, tenant::text FROM kra_fixture.dispatch(\
$1::text::kra_fixture.digest,$2::text::kra_fixture.operation,$3::text::kra_fixture.digest,\
$4::text::kra_fixture.digest,$5::text::kra_fixture.digest,$6::text::kra_fixture.digest,$7::text::kra_fixture.digest)";
const FINISH: &str = "SELECT kra_fixture.finish(\
$1::text::kra_fixture.digest,$2::text::kra_fixture.operation,$3::text::kra_fixture.digest,\
$4::text::kra_fixture.digest,$5::text)";

fn execute(client: &mut Client, port: u16, request: Request) -> Result<Value, Failure> {
    let mut tx = client.transaction().map_err(|_| "unavailable")?;
    // Verify the effective socket and PostgreSQL identity before any effect.
    let identity = tx.query_one(
        "SELECT current_database()::text, current_user::text, session_user::text, host(inet_server_addr()), inet_server_port()",
        &[],
    ).map_err(|_| "unavailable")?;
    let database: String = identity.try_get(0).map_err(|_| "unavailable")?;
    let current: String = identity.try_get(1).map_err(|_| "unavailable")?;
    let session: String = identity.try_get(2).map_err(|_| "unavailable")?;
    let host: Option<String> = identity.try_get(3).map_err(|_| "unavailable")?;
    let effective_port: Option<i32> = identity.try_get(4).map_err(|_| "unavailable")?;
    if database != "kra_phase3_fixture"
        || current != "fixture_dispatch_login"
        || session != "fixture_dispatch_login"
        || host.as_deref() != Some("127.0.0.1")
        || effective_port != Some(i32::from(port))
    {
        return Err("unavailable");
    }
    let response = match request {
        Request::Dispatch {
            credential,
            operation,
            context,
            purpose,
            idem_key,
            fingerprint,
            ticket,
        } => {
            let row = tx
                .query_one(
                    DISPATCH,
                    &[
                        &credential,
                        &operation,
                        &context,
                        &purpose,
                        &idem_key,
                        &fingerprint,
                        &ticket,
                    ],
                )
                .map_err(|_| "unavailable")?;
            let decision: String = row.try_get(0).map_err(|_| "unavailable")?;
            let tenant: Option<String> = row.try_get(1).map_err(|_| "unavailable")?;
            let expect_tenant = match decision.as_str() {
                "unauthenticated" | "denied" | "rate-limited" | "invalid-idempotency" => false,
                "authorized"
                | "reserved"
                | "conflict"
                | "pending"
                | "completed"
                | "unknown"
                | "reconciled-applied"
                | "reconciled-not-applied" => true,
                _ => return Err("unavailable"),
            };
            if (expect_tenant && !tenant.as_deref().is_some_and(digest))
                || (!expect_tenant && tenant.is_some())
            {
                return Err("unavailable");
            }
            json!({"decision":decision,"tenant":tenant})
        }
        Request::Finish {
            tenant,
            operation,
            idem_key,
            ticket,
            state,
        } => {
            let row = tx
                .query_one(FINISH, &[&tenant, &operation, &idem_key, &ticket, &state])
                .map_err(|_| "unavailable")?;
            let finished: bool = row.try_get(0).map_err(|_| "unavailable")?;
            json!({"finished":finished})
        }
    };
    // A lost commit acknowledgement never becomes an authorization decision.
    // Only the database may decide whether any effect is present; never retry.
    tx.commit().map_err(|_| "unavailable")?;
    Ok(response)
}

enum Line {
    End,
    Oversized,
    Unterminated,
    Data(Vec<u8>),
}
// Drain oversized lines without ever allocating more than MAX_LINE.
fn line(input: &mut impl BufRead) -> io::Result<Line> {
    let mut out = Vec::new();
    let mut oversized = false;
    loop {
        let buf = input.fill_buf()?;
        if buf.is_empty() {
            return Ok(if oversized {
                Line::Oversized
            } else if out.is_empty() {
                Line::End
            } else {
                Line::Unterminated
            });
        }
        let end = buf.iter().position(|b| *b == b'\n');
        let len = end.unwrap_or(buf.len());
        if !oversized && len <= MAX_LINE - out.len() {
            out.extend_from_slice(&buf[..len]);
        } else {
            oversized = true;
        }
        input.consume(len + usize::from(end.is_some()));
        if end.is_some() {
            return Ok(if oversized {
                Line::Oversized
            } else {
                Line::Data(out)
            });
        }
    }
}
fn write(output: &mut impl Write, result: Result<Value, Failure>) -> io::Result<()> {
    let result = result.unwrap_or_else(|e| json!({"error":e}));
    serde_json::to_writer(&mut *output, &result).map_err(io::Error::other)?;
    output.write_all(b"\n")?;
    output.flush()
}
fn main() {
    if env::var("KRA_PHASE3_HTTP").as_deref() == Ok("1") {
        if phase3_http::run().is_err() {
            std::process::exit(1);
        }
        return;
    }
    let mut output = io::stdout().lock();
    if env::vars_os().any(|(key, _)| key.to_string_lossy().starts_with("PG")) {
        let _ = write(&mut output, Err("invalid"));
        std::process::exit(1);
    }
    let cfg = match FixtureConfig::read_with(|key| env::var(key).ok()) {
        Ok(c) => c,
        Err(e) => {
            let _ = write(&mut output, Err(e));
            std::process::exit(1);
        }
    };
    let mut input = io::stdin().lock();
    let mut client: Option<Client> = None;
    loop {
        let request = match line(&mut input) {
            Ok(Line::End) => break,
            Ok(Line::Oversized | Line::Unterminated) => Err("invalid"),
            Ok(Line::Data(bytes)) => parse(&bytes),
            Err(_) => {
                let _ = write(&mut output, Err("invalid"));
                break;
            }
        };
        let result = request.and_then(|req| {
            if client.is_none() {
                client = Some(cfg.connect()?);
            }
            let result = execute(client.as_mut().ok_or("unavailable")?, cfg.port, req);
            if result.is_err() {
                client = None;
            } // future inputs reconnect; no retry of this operation
            result
        });
        if write(&mut output, result).is_err() {
            break;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn config_requires_explicit_scope() {
        let base = std::collections::BTreeMap::from([
            ("KRA_PHASE3_FIXTURE", "1"),
            ("KRA_PHASE3_HOST", "127.0.0.1"),
            ("KRA_PHASE3_DATABASE", "kra_phase3_fixture"),
            ("KRA_PHASE3_USER", "fixture_dispatch_login"),
            ("KRA_PHASE3_PORT", "5432"),
            ("KRA_PHASE3_PASSWORD", "fixture-password"),
        ]);
        assert!(FixtureConfig::read_with(|k| base.get(k).map(|s| s.to_string())).is_ok());
        for name in base.keys() {
            assert!(
                FixtureConfig::read_with(|k| if k == *name {
                    None
                } else {
                    base.get(k).map(|s| s.to_string())
                })
                .is_err()
            );
        }
        for port in ["0", "65536", "-1", "+2", " 2", "abc", "01", "0000"] {
            assert!(
                FixtureConfig::read_with(|k| if k == "KRA_PHASE3_PORT" {
                    Some(port.into())
                } else {
                    base.get(k).map(|s| s.to_string())
                })
                .is_err()
            );
        }
    }
    #[test]
    fn password_is_bounded_and_has_no_nul() {
        let base = std::collections::BTreeMap::from([
            ("KRA_PHASE3_FIXTURE", "1"),
            ("KRA_PHASE3_HOST", "127.0.0.1"),
            ("KRA_PHASE3_DATABASE", "kra_phase3_fixture"),
            ("KRA_PHASE3_USER", "fixture_dispatch_login"),
            ("KRA_PHASE3_PORT", "5432"),
        ]);
        for password in ["".to_owned(), "bad\0value".to_owned(), "x".repeat(4097)] {
            assert!(
                FixtureConfig::read_with(|key| if key == "KRA_PHASE3_PASSWORD" {
                    Some(password.clone())
                } else {
                    base.get(key).map(|s| s.to_string())
                })
                .is_err()
            );
        }
        assert!(
            FixtureConfig::read_with(|key| if key == "KRA_PHASE3_PASSWORD" {
                Some("x".repeat(4096))
            } else {
                base.get(key).map(|s| s.to_string())
            })
            .is_ok()
        );
    }
    #[test]
    fn only_lf_terminated_lines_are_accepted() {
        let mut cursor = io::Cursor::new(b"{}".to_vec());
        assert!(matches!(line(&mut cursor).unwrap(), Line::Unterminated));
        assert!(matches!(line(&mut cursor).unwrap(), Line::End));
        let mut exactly = vec![b'a'; MAX_LINE];
        exactly.push(b'\n');
        assert!(
            matches!(line(&mut io::Cursor::new(exactly)).unwrap(),Line::Data(b) if b.len()==MAX_LINE)
        );
    }
    #[test]
    fn parser_exact_and_typed() {
        let d = "a".repeat(64);
        let mut req = json!({"action":"dispatch","credential":d,"operation":"kra:fixture","context":d,"purpose":d,"idem_key":null,"fingerprint":null,"ticket":null});
        assert!(parse(&serde_json::to_vec(&req).unwrap()).is_ok());
        req["ticket"] = json!(d);
        assert!(parse(&serde_json::to_vec(&req).unwrap()).is_err());
        req["idem_key"] = json!(d);
        req["fingerprint"] = json!(d);
        assert!(parse(&serde_json::to_vec(&req).unwrap()).is_ok());
        req["operation"] = json!("kra:BAD");
        assert!(parse(&serde_json::to_vec(&req).unwrap()).is_err());
        assert!(parse(br#"{"action":"finish","action":"dispatch"}"#).is_err());
        let mut finish = json!({"action":"finish","tenant":d,"operation":"oscu:fixture","idem_key":d,"ticket":d,"state":"unknown"});
        assert!(parse(&serde_json::to_vec(&finish).unwrap()).is_ok());
        finish["state"] = json!("pending");
        assert!(parse(&serde_json::to_vec(&finish).unwrap()).is_err());
        finish["state"] = json!("completed");
        finish["extra"] = json!("no");
        assert!(parse(&serde_json::to_vec(&finish).unwrap()).is_err());
    }
    #[test]
    fn oversized_drains_next_line() {
        let mut bytes = vec![b'a'; MAX_LINE + 1];
        bytes.extend_from_slice(b"\n{}\n");
        let mut cursor = io::Cursor::new(bytes);
        assert!(matches!(line(&mut cursor).unwrap(), Line::Oversized));
        assert!(matches!(line(&mut cursor).unwrap(),Line::Data(b) if b==b"{}"));
        assert!(matches!(line(&mut cursor).unwrap(), Line::End));
    }
}
