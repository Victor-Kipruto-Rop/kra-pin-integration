//! Native, test-only evaluation of the documented synthetic contract examples.
//! Never linked into the HTTP server or used to authorize upstream requests.
use serde::de::{self, Deserialize, Deserializer, MapAccess, SeqAccess, Visitor};
use serde_json::{Map, Number, Value, json};
use std::{collections::HashSet, fmt};

const MAX_BYTES: usize = 65_536;
const VERSION: &str = "2026-12-28.fixture.1";
const REVIEW: &[u8] = include_bytes!("../../../contracts/phase2-contract-review.json");
const VECTORS: &[u8] = include_bytes!("../../../contracts/fixtures/phase2-vectors.json");

struct Strict(Value);
impl<'de> Deserialize<'de> for Strict {
    fn deserialize<D: Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
        struct StrictVisitor;
        impl<'de> Visitor<'de> for StrictVisitor {
            type Value = Strict;
            fn expecting(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
                f.write_str("strict JSON")
            }
            fn visit_bool<E: de::Error>(self, v: bool) -> Result<Strict, E> {
                Ok(Strict(Value::Bool(v)))
            }
            fn visit_i64<E: de::Error>(self, v: i64) -> Result<Strict, E> {
                Ok(Strict(Value::Number(v.into())))
            }
            fn visit_u64<E: de::Error>(self, v: u64) -> Result<Strict, E> {
                Ok(Strict(Value::Number(v.into())))
            }
            fn visit_f64<E: de::Error>(self, v: f64) -> Result<Strict, E> {
                Number::from_f64(v)
                    .map(|n| Strict(Value::Number(n)))
                    .ok_or_else(|| E::custom("invalid number"))
            }
            fn visit_str<E: de::Error>(self, v: &str) -> Result<Strict, E> {
                Ok(Strict(Value::String(v.into())))
            }
            fn visit_unit<E: de::Error>(self) -> Result<Strict, E> {
                Ok(Strict(Value::Null))
            }
            fn visit_none<E: de::Error>(self) -> Result<Strict, E> {
                Ok(Strict(Value::Null))
            }
            fn visit_seq<A: SeqAccess<'de>>(self, mut seq: A) -> Result<Strict, A::Error> {
                let mut out = Vec::new();
                while let Some(Strict(v)) = seq.next_element()? {
                    out.push(v);
                }
                Ok(Strict(Value::Array(out)))
            }
            fn visit_map<A: MapAccess<'de>>(self, mut map: A) -> Result<Strict, A::Error> {
                let mut out = Map::new();
                while let Some((k, Strict(v))) = map.next_entry::<String, Strict>()? {
                    if out.insert(k, v).is_some() {
                        return Err(de::Error::custom("duplicate member"));
                    }
                }
                Ok(Strict(Value::Object(out)))
            }
        }
        d.deserialize_any(StrictVisitor)
    }
}
fn decode(raw: &[u8]) -> Option<Value> {
    if raw.is_empty() || raw.len() > MAX_BYTES {
        return None;
    }
    let Strict(value) = serde_json::from_slice(raw).ok()?;
    value.is_object().then_some(value)
}

fn supported(schema: &Value) -> bool {
    if schema == &Value::Bool(false) {
        return true;
    }
    let Some(obj) = schema.as_object() else {
        return false;
    };
    let allowed: &[&str] = match schema["type"].as_str() {
        Some("object") => &["type", "properties", "required", "additionalProperties"],
        Some("array") => &["type", "items", "maxItems"],
        Some("string") => &["type", "minLength", "maxLength", "pattern", "enum", "const"],
        _ => return false,
    };
    if obj.keys().any(|k| !allowed.contains(&k.as_str())) {
        return false;
    }
    match schema["type"].as_str() {
        Some("object") => {
            let (Some(props), Some(required)) = (
                schema["properties"].as_object(),
                schema["required"].as_array(),
            ) else {
                return false;
            };
            schema["additionalProperties"] == Value::Bool(false)
                && required
                    .iter()
                    .all(|k| k.as_str().is_some_and(|k| props.contains_key(k)))
                && props.values().all(supported)
        }
        Some("array") => schema["maxItems"].as_u64().is_some() && supported(&schema["items"]),
        Some("string") => {
            ["minLength", "maxLength"]
                .into_iter()
                .all(|k| schema.get(k).is_none_or(|v| v.as_u64().is_some()))
                && schema.get("pattern").is_none_or(|p| {
                    matches!(
                        p.as_str(),
                        Some("^[A-Z][0-9]{9}[A-Z]$" | "^[0-9]{2}/[0-9]{2}/[0-9]{4}$")
                    )
                })
                && schema
                    .get("enum")
                    .is_none_or(|v| v.as_array().is_some_and(|a| a.iter().all(Value::is_string)))
                && schema.get("const").is_none_or(Value::is_string)
        }
        _ => false,
    }
}
fn match_pattern(v: &str, p: &str) -> bool {
    let b = v.as_bytes();
    match p {
        "^[A-Z][0-9]{9}[A-Z]$" => {
            b.len() == 11
                && b[0].is_ascii_uppercase()
                && b[10].is_ascii_uppercase()
                && b[1..10].iter().all(u8::is_ascii_digit)
        }
        "^[0-9]{2}/[0-9]{2}/[0-9]{4}$" => {
            b.len() == 10
                && b[2] == b'/'
                && b[5] == b'/'
                && b.iter()
                    .enumerate()
                    .all(|(i, c)| i == 2 || i == 5 || c.is_ascii_digit())
        }
        _ => false,
    }
}
fn matches_schema(v: &Value, schema: &Value) -> bool {
    match schema["type"].as_str() {
        Some("object") => {
            let Some(obj) = v.as_object() else {
                return false;
            };
            let props = schema["properties"].as_object().unwrap();
            schema["required"]
                .as_array()
                .unwrap()
                .iter()
                .all(|k| obj.contains_key(k.as_str().unwrap()))
                && obj
                    .iter()
                    .all(|(k, v)| props.get(k).is_some_and(|s| matches_schema(v, s)))
        }
        Some("array") => v.as_array().is_some_and(|items| {
            items.len() as u64 <= schema["maxItems"].as_u64().unwrap()
                && items.iter().all(|i| matches_schema(i, &schema["items"]))
        }),
        Some("string") => v.as_str().is_some_and(|s| {
            let len = s.chars().count() as u64;
            len >= schema["minLength"].as_u64().unwrap_or(0)
                && len <= schema["maxLength"].as_u64().unwrap_or(MAX_BYTES as u64)
                && !s.trim().is_empty()
                && s.chars().all(|c| !c.is_control())
                && schema
                    .get("pattern")
                    .is_none_or(|p| match_pattern(s, p.as_str().unwrap()))
                && schema
                    .get("enum")
                    .is_none_or(|a| a.as_array().unwrap().contains(v))
                && schema.get("const").is_none_or(|c| c == v)
        }),
        _ => false,
    }
}
fn registry() -> Option<Value> {
    // Review metadata is checked independently. Any unfamiliar schema is fail-closed.
    let r: Value = serde_json::from_slice(REVIEW).ok()?;
    if r["version"] != VERSION {
        return None;
    }
    let mut ids = HashSet::new();
    let mut reviewed = 0;
    for row in r["services"].as_array()? {
        if !ids.insert(row["id"].as_str()?) || row["live_enabled"] != Value::Bool(false) {
            return None;
        }
        if row["review_status"] == "example_shape_testable" {
            reviewed += 1;
            let expected = match row["id"].as_str()? {
                "fetch-taxpayer-obligations" => "obligation-list",
                "know-kra-tax-service-office" => "station",
                "excise-license-checker-by-pin" => "excise-list",
                _ => return None,
            };
            if row["projection"] != expected
                || !supported(&row["request"])
                || !supported(&row["response"])
                || row.get("negative_response").is_some_and(|s| !supported(s))
            {
                return None;
            }
        }
    }
    if ids.len() != 22 || reviewed != 3 {
        return None;
    }
    Some(r)
}
fn iso_date(s: &str) -> Option<String> {
    if !match_pattern(s, "^[0-9]{2}/[0-9]{2}/[0-9]{4}$") {
        return None;
    }
    let day = s[..2].parse::<u32>().ok()?;
    let month = s[3..5].parse::<u32>().ok()?;
    let year = s[6..].parse::<u32>().ok()?;
    if year == 0 || month == 0 || month > 12 {
        return None;
    }
    let leap = year % 4 == 0 && (year % 100 != 0 || year % 400 == 0);
    let days = match month {
        2 => {
            if leap {
                29
            } else {
                28
            }
        }
        4 | 6 | 9 | 11 => 30,
        _ => 31,
    };
    if day == 0 || day > days {
        return None;
    }
    Some(format!("{year:04}-{month:02}-{day:02}"))
}
fn outcome(name: &str) -> Value {
    json!({"outcome":name,"synthetic":true})
}
fn projection(kind: &str, req: &Value, body: &Value) -> Option<Value> {
    match kind {
        "obligation-list" => {
            let mut ids = HashSet::new();
            let mut result = Vec::new();
            for item in body["ObligationsList"].as_array()? {
                if !ids.insert(item["obligationId"].as_str()?) {
                    return None;
                }
                result.push(json!({"id":item["obligationId"],"name":item["obligationName"],"type":item["obligationType"]}));
            }
            Some(json!({"obligations":result,"subject_echo_verified":false}))
        }
        "station" => {
            let station = &body["STATIONDATA"];
            if station["kraPin"] != req["kraPin"] {
                return None;
            }
            Some(json!({"station_name":station["stationName"],"subject_echo_verified":true}))
        }
        "excise-list" => {
            if body["PIN_Details"]["PINNo"] != req["PINNo"] {
                return None;
            }
            let mut ids = HashSet::new();
            let mut result = Vec::new();
            for item in body["ExciseLicenceDetails"].as_array()? {
                if !ids.insert(item["ExciseLicenceNo"].as_str()?) {
                    return None;
                }
                result.push(json!({"class_of_goods":item["ClassOfGoods"],"issue_date":iso_date(item["DateOfIssue"].as_str()?)?,"small_brewer":item["isSmallBrewer"]=="Y"}));
            }
            Some(json!({"licence_records":result,"subject_echo_verified":true}))
        }
        _ => None,
    }
}
fn evaluate_fixture(id: &str, request: &[u8], status: &Value, response: &[u8]) -> Value {
    let Some(registry) = registry() else {
        return outcome("contract_unreviewed");
    };
    let Some(s) = registry["services"].as_array().and_then(|rows| {
        rows.iter()
            .find(|row| row["id"] == id && row["review_status"] == "example_shape_testable")
    }) else {
        return outcome("contract_unreviewed");
    };
    let Some(req) = decode(request).filter(|v| matches_schema(v, &s["request"])) else {
        return outcome("invalid_request");
    };
    if status.as_i64() != Some(200) {
        return outcome("unrecognized_response");
    }
    let Some(body) = decode(response) else {
        return outcome("unrecognized_response");
    };
    if s.get("negative_response")
        .is_some_and(|schema| matches_schema(&body, schema))
    {
        return outcome("documented_negative_example");
    }
    if !matches_schema(&body, &s["response"]) {
        return outcome("unrecognized_response");
    }
    let Some(data) = projection(s["projection"].as_str().unwrap(), &req, &body) else {
        return outcome("unrecognized_response");
    };
    json!({"outcome":"documented_positive_example","synthetic":true,"data":data})
}

#[test]
fn all_canonical_shared_vectors() {
    let r = registry().expect("valid exact review registry");
    assert_eq!(
        r["services"]
            .as_array()
            .unwrap()
            .iter()
            .filter(|s| s["review_status"] == "example_shape_testable")
            .count(),
        3
    );
    let fixtures: Value = serde_json::from_slice(VECTORS).unwrap();
    assert_eq!(fixtures["version"], VERSION);
    assert_eq!(fixtures["synthetic_only"], true);
    let rows = fixtures["vectors"].as_array().unwrap();
    assert_eq!(rows.len(), 52);
    for row in rows {
        let actual = evaluate_fixture(
            row["service"].as_str().unwrap(),
            row["request_json"].as_str().unwrap().as_bytes(),
            &row["http_status"],
            row["response_json"].as_str().unwrap().as_bytes(),
        );
        assert_eq!(actual, row["expected"], "fixture {}", row["id"]);
    }
}

#[test]
fn malformed_raw_json_is_never_accepted() {
    let oversized = vec![b' '; MAX_BYTES + 1];
    let bad: &[&[u8]] = &[
        b"",
        b"\xff",
        b"{\"x\":{\"a\":1,\"a\":2}}",
        b"{\"x\":NaN}",
        &oversized,
    ];
    let id = "fetch-taxpayer-obligations";
    let good_req = br#"{"taxPayerPin":"A000000000B"}"#;
    let good_res =
        br#"{"ResponseCode":"20000","ResponseMsg":"Fixture","Status":"OK","ObligationsList":[]}"#;
    for raw in bad {
        assert_eq!(
            evaluate_fixture(id, raw, &json!(200), good_res),
            outcome("invalid_request")
        );
        assert_eq!(
            evaluate_fixture(id, good_req, &json!(200), raw),
            outcome("unrecognized_response")
        );
    }
    for status in [json!("200"), json!(200.0), json!(true), json!(201)] {
        assert_eq!(
            evaluate_fixture(id, good_req, &status, good_res),
            outcome("unrecognized_response")
        );
    }
}
#[test]
fn leap_year_rules() {
    assert_eq!(iso_date("29/02/2000").as_deref(), Some("2000-02-29"));
    assert_eq!(iso_date("29/02/1900"), None);
    assert_eq!(iso_date("31/04/2024"), None);
    assert_eq!(iso_date("01/01/0000"), None);
}
