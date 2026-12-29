//! Synthetic loopback harness. This is compiled ONLY into the fixture example.
use super::{FixtureConfig, Request as DbRequest, digest, execute};
use axum::{
    Json, Router,
    body::to_bytes,
    extract::{Path, Request, State},
    http::{HeaderMap, HeaderValue, StatusCode},
    middleware::{self, Next},
    response::{IntoResponse, Response},
};
use serde::de::{self, Deserialize, Deserializer, MapAccess, Visitor};
use serde_json::Value;
use serde_json::json;
use sha2::{Digest, Sha256};
use std::{
    env,
    fs::File,
    io::{Read, Write},
    net::{Ipv4Addr, SocketAddr, TcpStream},
    sync::Arc,
    time::Duration,
};

struct Config {
    db: FixtureConfig,
    key: [u8; 32],
    token: String,
    effect_port: u16,
}
fn port(name: &str) -> Result<u16, ()> {
    let raw = env::var(name).map_err(|_| ())?;
    let p = raw.parse::<u16>().map_err(|_| ())?;
    if p == 0 || p.to_string() != raw {
        return Err(());
    }
    Ok(p)
}
fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}
fn hmac(key: &[u8; 32], domain: &str, parts: &[&str]) -> String {
    // RFC 2104 HMAC with SHA-256's 64-byte block size; fixed 32-byte key.
    let mut inner = [0x36u8; 64];
    let mut outer = [0x5cu8; 64];
    for (i, k) in key.iter().enumerate() {
        inner[i] ^= k;
        outer[i] ^= k;
    }
    let mut hasher = Sha256::new();
    hasher.update(inner);
    hasher.update(b"kra-http-fixture-v1\0");
    hasher.update(domain.as_bytes());
    for part in parts {
        hasher.update(b"\0");
        hasher.update(part.as_bytes());
    }
    let intermediate = hasher.finalize();
    let mut hasher = Sha256::new();
    hasher.update(outer);
    hasher.update(intermediate);
    hex(&hasher.finalize())
}
fn ticket(key: &[u8; 32]) -> Result<String, ()> {
    let mut bytes = [0u8; 32];
    File::open("/dev/urandom")
        .and_then(|mut f| f.read_exact(&mut bytes))
        .map_err(|_| ())?;
    Ok(hmac(key, "ticket", &[&hex(&bytes)]))
}
fn err(code: u16, msg: &str) -> Response {
    let mut res = (
        StatusCode::from_u16(code).unwrap(),
        Json(json!({"error":msg})),
    )
        .into_response();
    if code == 429 {
        res.headers_mut()
            .insert("retry-after", HeaderValue::from_static("60"));
    }
    res
}
fn ok(status: &str) -> Response {
    Json(json!({"status":status,"mock":true})).into_response()
}
async fn headers(req: Request, next: Next) -> Response {
    let mut res = next.run(req).await;
    res.headers_mut()
        .insert("cache-control", HeaderValue::from_static("no-store"));
    res.headers_mut().insert(
        "x-content-type-options",
        HeaderValue::from_static("nosniff"),
    );
    res
}
fn single<'a>(h: &'a HeaderMap, name: &str) -> Option<&'a str> {
    let mut vals = h.get_all(name).iter();
    let first = vals.next()?.to_str().ok()?;
    vals.next().is_none().then_some(first)
}
struct Body {
    consent: Option<bool>,
    payload: Payload,
}
struct Payload {
    subject: String,
    branch: String,
    device: String,
    purpose: String,
    value: String,
}
impl<'de> Deserialize<'de> for Body {
    fn deserialize<D: Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
        struct BodyVisitor;
        impl<'de> Visitor<'de> for BodyVisitor {
            type Value = Body;
            fn expecting(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
                f.write_str("fixture body")
            }
            fn visit_map<A: MapAccess<'de>>(self, mut map: A) -> Result<Body, A::Error> {
                let mut consent = None;
                let mut payload = None;
                while let Some(key) = map.next_key::<String>()? {
                    match key.as_str() {
                        "consent" if consent.is_none() => {
                            let value = map.next_value::<Value>()?;
                            consent = Some(
                                value
                                    .as_bool()
                                    .ok_or_else(|| de::Error::custom("invalid consent"))?,
                            );
                        }
                        "payload" if payload.is_none() => {
                            let super::Object(obj) = map.next_value::<super::Object>()?;
                            if !super::exact(
                                &obj,
                                &["subject", "branch", "device", "purpose", "value"],
                            ) {
                                return Err(de::Error::custom("invalid payload"));
                            }
                            let field = |name| {
                                super::string(&obj, name, fixture_value).map_err(de::Error::custom)
                            };
                            payload = Some(Payload {
                                subject: field("subject")?,
                                branch: field("branch")?,
                                device: field("device")?,
                                purpose: field("purpose")?,
                                value: field("value")?,
                            });
                        }
                        _ => return Err(de::Error::custom("invalid property")),
                    }
                }
                Ok(Body {
                    consent,
                    payload: payload.ok_or_else(|| de::Error::custom("missing payload"))?,
                })
            }
        }
        d.deserialize_map(BodyVisitor)
    }
}
fn fixture_value(s: &str) -> bool {
    s.strip_prefix("fixture-").is_some_and(|v| {
        (1..=64).contains(&v.len())
            && v.bytes()
                .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-')
    })
}
fn valid_idem(s: &str) -> bool {
    (16..=128).contains(&s.len())
        && s.bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'.' | b'_' | b':' | b'-'))
}
fn confirmed_response(response: &[u8]) -> bool {
    if !response.ends_with(b"\r\n\r\n") {
        return false;
    }
    let Ok(text) = std::str::from_utf8(response) else {
        return false;
    };
    let mut lines = text.trim_end_matches("\r\n").split("\r\n");
    let Some(status) = lines.next() else {
        return false;
    };
    let mut parts = status.splitn(3, ' ');
    if !matches!(parts.next(), Some("HTTP/1.0" | "HTTP/1.1")) || parts.next() != Some("204") {
        return false;
    }
    let mut len_seen = false;
    for line in lines {
        let Some((name, value)) = line.split_once(':') else {
            return false;
        };
        if name.is_empty() || !name.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-') {
            return false;
        }
        if name.eq_ignore_ascii_case("transfer-encoding") {
            return false;
        }
        if name.eq_ignore_ascii_case("content-length") {
            if len_seen || value.trim() != "0" {
                return false;
            }
            len_seen = true;
        }
    }
    true
}
fn effect(c: &Config, kind: &str) -> bool {
    // One fixed loopback request. No redirects, DNS, proxies or retry.
    let action = || -> std::io::Result<bool> {
        let addr = SocketAddr::from((Ipv4Addr::LOCALHOST, c.effect_port));
        let mut sock = TcpStream::connect_timeout(&addr, Duration::from_secs(3))?;
        sock.set_read_timeout(Some(Duration::from_secs(3)))?;
        sock.set_write_timeout(Some(Duration::from_secs(3)))?;
        let body = format!("{{\"kind\":\"{kind}\"}}");
        write!(
            sock,
            "POST /effect HTTP/1.1\r\nHost: 127.0.0.1:{}\r\nAuthorization: Bearer {}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
            c.effect_port,
            c.token,
            body.len(),
            body
        )?;
        sock.flush()?;
        // Require a complete bounded header block, not merely a status prefix.
        let mut response = Vec::with_capacity(1024);
        let started = std::time::Instant::now();
        while response.len() < 8192 {
            let remaining = Duration::from_secs(3).saturating_sub(started.elapsed());
            if remaining.is_zero() {
                return Ok(false);
            }
            sock.set_read_timeout(Some(remaining))?;
            let mut byte = [0u8; 1];
            if sock.read(&mut byte)? != 1 {
                return Ok(false);
            }
            response.push(byte[0]);
            if response.ends_with(b"\r\n\r\n") {
                return Ok(confirmed_response(&response));
            }
        }
        Ok(false)
    };
    action().unwrap_or(false)
}
async fn handle(
    State(c): State<Arc<Config>>,
    Path(service): Path<String>,
    req: Request,
) -> Response {
    let write = match service.as_str() {
        "pin-checker-by-pin" => false,
        "nil-return-filing" => true,
        _ => return err(404, "not_found"),
    };
    let Some(raw_key) = single(req.headers(), "x-api-key")
        .filter(|v| v.strip_prefix("fixture-key-").is_some_and(digest))
        .map(str::to_owned)
    else {
        return err(401, "unauthenticated");
    };
    let idem = if write {
        let Some(v) = single(req.headers(), "idempotency-key")
            .filter(|v| valid_idem(v))
            .map(str::to_owned)
        else {
            return err(400, "invalid");
        };
        Some(v)
    } else {
        None
    };
    let Ok(bytes) = to_bytes(req.into_body(), 8192).await else {
        return err(422, "invalid");
    };
    // serde rejects duplicate properties in both structs, unknown fields and wrong types.
    let Ok(body) = serde_json::from_slice::<Body>(&bytes) else {
        return err(422, "invalid");
    };
    if body.consent != Some(true) {
        return err(400, "invalid");
    }
    let p = body.payload;
    if ![&p.subject, &p.branch, &p.device, &p.purpose, &p.value]
        .into_iter()
        .all(|s| fixture_value(s))
    {
        return err(422, "invalid");
    }
    tokio::task::spawn_blocking(move || {
        let op = format!("kra:{service}");
        let credential = hmac(&c.key, "credential", &[&raw_key]);
        let context = hmac(&c.key, "context", &[&p.subject, &p.branch, &p.device]);
        let purpose = hmac(&c.key, "purpose", &[&p.purpose]);
        let idem_key = idem.as_ref().map(|i| hmac(&c.key, "idem", &[i]));
        let fingerprint = idem.as_ref().map(|_| {
            hmac(
                &c.key,
                "fingerprint",
                &[&p.subject, &p.branch, &p.device, &p.purpose, &p.value],
            )
        });
        let reservation = if write {
            match ticket(&c.key) {
                Ok(t) => Some(t),
                Err(_) => return err(503, "unavailable"),
            }
        } else {
            None
        };
        let Ok(mut client) = c.db.connect() else {
            return err(503, "unavailable");
        };
        let Ok(result) = execute(
            &mut client,
            c.db.port,
            DbRequest::Dispatch {
                credential,
                operation: op.clone(),
                context,
                purpose,
                idem_key: idem_key.clone(),
                fingerprint,
                ticket: reservation.clone(),
            },
        ) else {
            return err(503, "unavailable");
        };
        match result.get("decision").and_then(|v| v.as_str()) {
            Some("authorized") if !write => {
                if effect(&c, "read") {
                    ok("fixture_read")
                } else {
                    err(502, "outcome_unknown")
                }
            }
            Some("reserved") if write => {
                let (Some(tenant), Some(idem_key), Some(ticket)) = (
                    result.get("tenant").and_then(|v| v.as_str()),
                    idem_key,
                    reservation,
                ) else {
                    return err(503, "unavailable");
                };
                let succeeded = effect(&c, "write") && p.value != "fixture-uncertain";
                let result = execute(
                    &mut client,
                    c.db.port,
                    DbRequest::Finish {
                        tenant: tenant.to_owned(),
                        operation: op,
                        idem_key,
                        ticket,
                        state: if succeeded { "completed" } else { "unknown" }.to_owned(),
                    },
                );
                if !result.is_ok_and(|v| v.get("finished").and_then(|v| v.as_bool()) == Some(true))
                {
                    return err(503, "unavailable");
                }
                if succeeded {
                    ok("fixture_completed")
                } else {
                    err(502, "outcome_unknown")
                }
            }
            Some("completed" | "reconciled-applied") if write => ok("fixture_replayed"),
            Some("denied") => err(403, "denied"),
            Some("unauthenticated") => err(401, "unauthenticated"),
            Some("rate-limited") => err(429, "rate_limited"),
            Some("conflict") => err(409, "conflict"),
            Some("pending" | "unknown" | "reconciled-not-applied") => {
                err(409, "outcome_unresolved")
            }
            Some("invalid-idempotency") => err(400, "invalid"),
            _ => err(503, "unavailable"),
        }
    })
    .await
    .unwrap_or_else(|_| err(503, "unavailable"))
}
pub(super) fn run() -> Result<(), ()> {
    if env::vars_os().any(|(k, _)| k.to_string_lossy().starts_with("PG"))
        || env::var("KRA_PHASE3_HTTP").as_deref() != Ok("1")
    {
        return Err(());
    }
    let db = FixtureConfig::read_with(|k| env::var(k).ok()).map_err(|_| ())?;
    let http_port = port("KRA_PHASE3_HTTP_PORT")?;
    let effect_port = port("KRA_PHASE3_EFFECT_PORT")?;
    if http_port == db.port || http_port == effect_port || effect_port == db.port {
        return Err(());
    }
    let raw = env::var("KRA_PHASE3_HMAC_KEY").map_err(|_| ())?;
    let token = env::var("KRA_PHASE3_EFFECT_TOKEN").map_err(|_| ())?;
    if !digest(&raw) || !digest(&token) {
        return Err(());
    }
    let mut key = [0; 32];
    for (i, b) in key.iter_mut().enumerate() {
        *b = u8::from_str_radix(&raw[i * 2..i * 2 + 2], 16).map_err(|_| ())?;
    }
    let c = Arc::new(Config {
        db,
        key,
        token,
        effect_port,
    });
    tokio::runtime::Runtime::new()
        .map_err(|_| ())?
        .block_on(async {
            let router = kra_proxy::routes::register(Router::new(), handle)
                .fallback(|| async { err(404, "not_found") })
                .with_state(c)
                .layer(middleware::from_fn(headers));
            let listener = tokio::net::TcpListener::bind((Ipv4Addr::LOCALHOST, http_port))
                .await
                .map_err(|_| ())?;
            axum::serve(listener, router).await.map_err(|_| ())
        })
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn hmac_matches_independent_reference() {
        let key = std::array::from_fn(|i| i as u8);
        assert_eq!(
            hmac(&key, "credential", &["fixture-key-example"]),
            "e78078392c81b69d01472d956a9a653e22a78dff01894034803cdca2b5c6cd1f"
        );
    }
    #[test]
    fn effect_response_requires_complete_204() {
        assert!(confirmed_response(
            b"HTTP/1.0 204 No Content\r\nContent-Length: 0\r\n\r\n"
        ));
        assert!(confirmed_response(b"HTTP/1.1 204 No Content\r\n\r\n"));
        for raw in [
            b"HTTP/1.1 204 No Content\r\n".as_slice(),
            b"HTTP/1.1 302 Found\r\n\r\n",
            b"HTTP/1.1 204 No Content\r\nContent-Length: 1\r\n\r\n",
            b"HTTP/1.1 204 No Content\r\nTransfer-Encoding: chunked\r\n\r\n",
        ] {
            assert!(!confirmed_response(raw));
        }
    }
    #[test]
    fn strict_body_and_idempotency() {
        let valid = r#"{"consent":true,"payload":{"subject":"fixture-s","branch":"fixture-b","device":"fixture-d","purpose":"fixture-p","value":"fixture-v"}}"#;
        assert!(serde_json::from_str::<Body>(valid).unwrap().consent == Some(true));
        for invalid in [
            valid.replace("\"consent\":true", "\"consent\":true,\"consent\":true"),
            valid.replace(
                "\"branch\":\"fixture-b\"",
                "\"branch\":\"fixture-b\",\"branch\":\"fixture-b\"",
            ),
            valid.replace(
                "\"branch\":\"fixture-b\"",
                "\"branch\":\"fixture-b\",\"other\":1",
            ),
            valid.replace("fixture-b", "REAL"),
            valid.replace("true", "1"),
        ] {
            assert!(serde_json::from_str::<Body>(&invalid).is_err());
        }
        assert!(
            serde_json::from_str::<Body>(&valid.replace("true", "false"))
                .unwrap()
                .consent
                == Some(false)
        );
        assert!(
            serde_json::from_str::<Body>(&valid.replace("\"consent\":true,", ""))
                .unwrap()
                .consent
                .is_none()
        );
        assert!(valid_idem("fixture-idem-12345"));
        assert!(!valid_idem("short"));
    }
}
