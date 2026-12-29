mod catalog;

use axum::{
    Json, Router,
    body::to_bytes,
    extract::{Path, Request, State},
    http::{HeaderMap, HeaderValue, StatusCode},
    middleware::{self, Next},
    response::{IntoResponse, Response},
    routing::{get, post},
};
use serde::de::{self, Deserialize, Deserializer, MapAccess, Visitor};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    collections::{BTreeMap, HashMap, HashSet},
    env, fmt,
    net::{IpAddr, SocketAddr},
    sync::{Arc, Mutex},
    time::{Duration, Instant},
};
use subtle::ConstantTimeEq;

const MAX_BODY: usize = 65_536;
type Scopes = Vec<([u8; 32], HashSet<String>)>;
type Windows = Mutex<HashMap<[u8; 32], (Instant, u32)>>;
struct AppState {
    scopes: Scopes,
    windows: Windows,
}

struct UniqueMap(BTreeMap<String, Value>);
impl<'de> Deserialize<'de> for UniqueMap {
    fn deserialize<D: Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
        struct Unique;
        impl<'de> Visitor<'de> for Unique {
            type Value = UniqueMap;
            fn expecting(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
                f.write_str("JSON object with unique properties")
            }
            fn visit_map<M: MapAccess<'de>>(self, mut map: M) -> Result<UniqueMap, M::Error> {
                let mut out = BTreeMap::new();
                while let Some((key, value)) = map.next_entry()? {
                    if out.insert(key, value).is_some() {
                        return Err(de::Error::custom("duplicate property"));
                    }
                }
                Ok(UniqueMap(out))
            }
        }
        d.deserialize_map(Unique)
    }
}
fn hash(key: &str) -> [u8; 32] {
    Sha256::digest(key.as_bytes()).into()
}
fn hex(digest: &[u8; 32]) -> String {
    digest.iter().map(|b| format!("{b:02x}")).collect()
}
fn load_scopes(raw_keys: &str, raw_scopes: &str) -> Result<Scopes, &'static str> {
    let keys: Vec<_> = raw_keys
        .split(',')
        .map(str::trim)
        .filter(|k| !k.is_empty())
        .collect();
    if keys.is_empty() || keys.len() > 100 || keys.iter().any(|k| !(32..=256).contains(&k.len())) {
        return Err("Configure one to 100 proxy keys of 32-256 bytes.");
    }
    let UniqueMap(scopes) = serde_json::from_str(raw_scopes).map_err(|_| "Invalid scope JSON.")?;
    let mut out = Vec::new();
    let mut seen = HashSet::new();
    for key in keys {
        let digest = hash(key);
        if !seen.insert(digest) {
            return Err("Duplicate proxy key.");
        }
        let ids = scopes
            .get(&hex(&digest))
            .and_then(Value::as_array)
            .ok_or("Every key requires a scope array.")?;
        let mut allowed = HashSet::new();
        for value in ids {
            let id = value.as_str().ok_or("Invalid service scope.")?;
            if catalog::mutates(id).is_none() || !allowed.insert(id.to_owned()) {
                return Err("Unknown or duplicate service scope.");
            }
        }
        if allowed.is_empty() {
            return Err("Empty service scope.");
        }
        out.push((digest, allowed));
    }
    if scopes.len() != out.len() {
        return Err("Unknown key scope.");
    }
    Ok(out)
}
fn error(status: StatusCode, code: &str, message: &str) -> Response {
    (
        status,
        Json(json!({"error":{"code":code,"message":message}})),
    )
        .into_response()
}
fn single_header<'a>(headers: &'a HeaderMap, name: &str) -> Option<&'a str> {
    let mut values = headers.get_all(name).iter();
    let value = values.next()?.to_str().ok()?;
    if values.next().is_some() {
        None
    } else {
        Some(value)
    }
}
fn gate(state: &AppState, headers: &HeaderMap, service: &str) -> Result<(), Response> {
    let Some(key) = single_header(headers, "x-api-key").filter(|k| (32..=256).contains(&k.len()))
    else {
        return Err(error(
            StatusCode::UNAUTHORIZED,
            "unauthorized",
            "Missing or invalid proxy API key.",
        ));
    };
    let digest = hash(key);
    let mut caller = None;
    for (known, allowed) in &state.scopes {
        if bool::from(known.ct_eq(&digest)) {
            caller = Some(allowed);
        }
    }
    let Some(allowed) = caller else {
        return Err(error(
            StatusCode::UNAUTHORIZED,
            "unauthorized",
            "Missing or invalid proxy API key.",
        ));
    };
    if catalog::mutates(service).is_none() {
        return Err(error(
            StatusCode::NOT_FOUND,
            "unknown_service",
            "Unknown KRA service.",
        ));
    }
    if !allowed.contains(service) {
        return Err(error(
            StatusCode::FORBIDDEN,
            "forbidden",
            "API key lacks the service scope.",
        ));
    }
    let mut windows = state.windows.lock().map_err(|_| {
        error(
            StatusCode::SERVICE_UNAVAILABLE,
            "rate_unavailable",
            "Request guard unavailable.",
        )
    })?;
    let window = windows.entry(digest).or_insert((Instant::now(), 0));
    if window.0.elapsed() >= Duration::from_secs(60) {
        *window = (Instant::now(), 0);
    }
    if window.1 >= 30 {
        let mut result = error(
            StatusCode::TOO_MANY_REQUESTS,
            "rate_limited",
            "Rate limit exceeded.",
        );
        result
            .headers_mut()
            .insert("retry-after", HeaderValue::from_static("60"));
        return Err(result);
    }
    window.1 += 1;
    Ok(())
}
async fn body(req: Request) -> Result<UniqueMap, Response> {
    let media = single_header(req.headers(), "content-type").unwrap_or("");
    if media.split(';').next().unwrap_or("").trim() != "application/json" {
        return Err(error(
            StatusCode::UNSUPPORTED_MEDIA_TYPE,
            "unsupported_media_type",
            "Expected a JSON object.",
        ));
    }
    let bytes =
        match tokio::time::timeout(Duration::from_secs(10), to_bytes(req.into_body(), MAX_BODY))
            .await
        {
            Err(_) => {
                return Err(error(
                    StatusCode::REQUEST_TIMEOUT,
                    "request_timeout",
                    "Request body timed out.",
                ));
            }
            Ok(Err(_)) => {
                return Err(error(
                    StatusCode::PAYLOAD_TOO_LARGE,
                    "request_too_large",
                    "Request body exceeds limit or is invalid.",
                ));
            }
            Ok(Ok(bytes)) => bytes,
        };
    serde_json::from_slice(&bytes).map_err(|_| {
        error(
            StatusCode::UNPROCESSABLE_ENTITY,
            "invalid_input",
            "Invalid JSON object.",
        )
    })
}
fn consent(body: &UniqueMap) -> Result<(), Response> {
    if body.0.get("consent") != Some(&Value::Bool(true)) {
        return Err(error(
            StatusCode::BAD_REQUEST,
            "consent_required",
            "consent must be true.",
        ));
    }
    Ok(())
}
fn valid_idem(value: &str) -> bool {
    (16..=128).contains(&value.len())
        && value
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || matches!(c, b'.' | b'_' | b'-'))
}
async fn invoke(
    State(state): State<Arc<AppState>>,
    Path(service): Path<String>,
    req: Request,
) -> Response {
    if let Err(e) = gate(&state, req.headers(), &service) {
        return e;
    }
    let idem = single_header(req.headers(), "idempotency-key").is_some_and(valid_idem);
    let payload = match body(req).await {
        Ok(v) => v,
        Err(e) => return e,
    };
    if let Err(e) = consent(&payload) {
        return e;
    }
    if !payload.0.get("payload").is_some_and(Value::is_object) {
        return error(
            StatusCode::UNPROCESSABLE_ENTITY,
            "invalid_payload",
            "payload must be a JSON object.",
        );
    }
    if catalog::mutates(&service) == Some(true) && !idem {
        return error(
            StatusCode::BAD_REQUEST,
            "idempotency_required",
            "Idempotency-Key must be 16-128 URL-safe characters.",
        );
    }
    error(
        StatusCode::NOT_IMPLEMENTED,
        "offline_only",
        "Verified upstream contract and subject authority required; this template never submits KRA operations.",
    )
}
async fn verify_pin(State(state): State<Arc<AppState>>, req: Request) -> Response {
    verify(state, req, false).await
}
async fn verify_id(State(state): State<Arc<AppState>>, req: Request) -> Response {
    verify(state, req, true).await
}
async fn verify(state: Arc<AppState>, req: Request, by_id: bool) -> Response {
    if let Err(e) = gate(
        &state,
        req.headers(),
        if by_id {
            "pin-checker-by-id"
        } else {
            "pin-checker-by-pin"
        },
    ) {
        return e;
    }
    let payload = match body(req).await {
        Ok(v) => v,
        Err(e) => return e,
    };
    if let Err(e) = consent(&payload) {
        return e;
    }
    let identifier = payload
        .0
        .get(if by_id { "taxpayer_id" } else { "pin" })
        .and_then(Value::as_str)
        .unwrap_or("")
        .trim()
        .to_ascii_uppercase();
    if !(if by_id { 5..=20 } else { 9..=11 }).contains(&identifier.len())
        || !identifier.bytes().all(|c| c.is_ascii_alphanumeric())
    {
        return error(
            StatusCode::UNPROCESSABLE_ENTITY,
            "invalid_identifier",
            "Invalid identifier format.",
        );
    }
    if by_id
        && payload
            .0
            .get("taxpayer_type")
            .is_some_and(|v| v.as_str() != Some("KE"))
    {
        return error(
            StatusCode::UNPROCESSABLE_ENTITY,
            "invalid_taxpayer_type",
            "Only the synthetic KE fixture is supported.",
        );
    }
    let found = identifier == if by_id { "00000000" } else { "A000000000B" };
    Json(json!({"found":found,"pin":found.then_some("A000000000B"),"taxpayer_name":found.then_some("DEMO T*****"),"environment":"sandbox","mock":true,"raw":null})).into_response()
}
async fn headers(req: Request, next: Next) -> Response {
    let mut r = next.run(req).await;
    r.headers_mut()
        .insert("cache-control", HeaderValue::from_static("no-store"));
    r.headers_mut().insert(
        "x-content-type-options",
        HeaderValue::from_static("nosniff"),
    );
    r
}
#[tokio::main]
async fn main() -> Result<(), Box<dyn std::error::Error>> {
    if env::var("KRA_ENVIRONMENT").unwrap_or_else(|_| "sandbox".into()) != "sandbox"
        || env::var("KRA_MOCK").unwrap_or_else(|_| "true".into()) != "true"
    {
        return Err("Only offline sandbox mock mode is supported.".into());
    }
    let scopes = load_scopes(
        &env::var("PROXY_API_KEYS").unwrap_or_default(),
        &env::var("PROXY_API_KEY_SCOPES_JSON").unwrap_or_default(),
    )?;
    let port: u16 = env::var("PORT").unwrap_or_else(|_| "8000".into()).parse()?;
    if port == 0 {
        return Err("Invalid port.".into());
    }
    let host: IpAddr = env::var("HOST")
        .unwrap_or_else(|_| "127.0.0.1".into())
        .parse()?;
    let state = Arc::new(AppState {
        scopes,
        windows: Mutex::new(HashMap::new()),
    });
    let router = Router::new()
        .route("/health", get(|| async { Json(json!({"status":"ok","environment":"sandbox","mock":true,"services":catalog::SERVICES.len()})) }))
        .route("/v1/pin/verify", post(verify_pin))
        .route("/v1/pin/verify-by-id", post(verify_id))
        .fallback(|| async { error(StatusCode::NOT_FOUND, "not_found", "Unknown route.") })
        ;
    let router = kra_proxy::routes::register(router, invoke)
        .with_state(state)
        .layer(middleware::from_fn(headers));
    let listener = tokio::net::TcpListener::bind(SocketAddr::new(host, port)).await?;
    axum::serve(listener, router).await?;
    Ok(())
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn catalog_ids_are_unique() {
        assert_eq!(catalog::SERVICES.len(), 22);
        assert_eq!(
            catalog::SERVICES
                .iter()
                .map(|r| r.0)
                .collect::<HashSet<_>>()
                .len(),
            22
        );
    }
    #[test]
    fn scopes_fail_closed() {
        let key = "synthetic-key-only-not-a-credential";
        let d = hex(&hash(key));
        let valid = json!({d.clone():["pin-checker-by-pin"]}).to_string();
        assert!(load_scopes(key, &valid).is_ok());
        assert!(load_scopes(key, "{}").is_err());
        assert!(load_scopes(key, &json!({d:["unknown"]}).to_string()).is_err());
    }
    #[test]
    fn duplicate_top_level_properties_are_rejected() {
        assert!(serde_json::from_str::<UniqueMap>(r#"{"consent":false,"consent":true}"#).is_err());
    }
}
