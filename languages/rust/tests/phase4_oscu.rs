//! The official collection's redacted example shapes are not verified schemas.
//! This test suite exercises the actual native fixture SDK, never an HTTP client.
use kra_proxy::oscu::{FixtureError, FixtureResponse, OscuFixtureClient, inventory};
use serde_json::{Value, json};
use std::{
    cell::Cell,
    collections::{BTreeMap, HashSet},
    rc::Rc,
};

fn reviewed_examples() -> Value {
    serde_json::from_str(include_str!(
        "../../../contracts/fixtures/phase4-oscu-examples.json"
    ))
    .expect("canonical redacted example fixture")
}
fn context(row: &Value) -> BTreeMap<String, String> {
    row["headers"]
        .as_array()
        .unwrap()
        .iter()
        .map(|h| h.as_str().unwrap())
        .filter(|h| *h != "apigee_app_id")
        .map(|h| (h.to_owned(), "fixture-context".to_owned()))
        .collect()
}
#[test]
fn all_23_reviewed_example_shapes_preserve_method_path_and_headers() {
    let data = reviewed_examples();
    assert_eq!(data["scope"], "offline-example-shape-only");
    let rows = data["operations"].as_array().unwrap();
    let operations = inventory().unwrap();
    assert_eq!(rows.len(), 23);
    assert_eq!(rows.iter().filter(|r| r["mutates"] == true).count(), 11);
    assert_eq!(
        rows.iter()
            .map(|r| r["id"].as_str().unwrap())
            .collect::<HashSet<_>>()
            .len(),
        23
    );
    let client = OscuFixtureClient::new("fixture-app").unwrap();
    for row in rows {
        let id = row["id"].as_str().unwrap();
        let op = operations.iter().find(|op| op.id == id).unwrap();
        assert_eq!(op.method, row["method"]);
        assert_eq!(op.path, row["path"]);
        assert_eq!(op.mutates, row["mutates"]);
        assert_eq!(json!(op.headers), row["headers"]);
        assert_eq!(row["response_examples"], 0);
        assert!(row["payload"].is_object());
        // Preserve literal example names (including malformed source evidence):
        // normalized JSON here is just a redacted shape, not schema certification.
        if id == "branch-insurance-information" {
            assert_eq!(row["raw_json_valid"], false);
            assert!(row["payload"].get("isrccNm").is_some());
            assert!(row["payload"].get("isrcNm").is_none());
        }
        let ctx = context(row);
        let payload = row["payload"].clone();
        let expected_payload = payload.clone();
        let expected_method = op.method.clone();
        let expected_path = op.path.clone();
        let mut expected_headers = ctx.clone();
        expected_headers.extend([
            ("apigee_app_id".into(), "fixture-app".into()),
            ("Accept".into(), "application/json".into()),
            ("Content-Type".into(), "application/json".into()),
        ]);
        let calls = Rc::new(Cell::new(0));
        let observed = calls.clone();
        let result = client
            .invoke(id, payload, &ctx, op.mutates, &mut move |request| {
                observed.set(observed.get() + 1);
                assert_eq!(request.method, expected_method);
                assert_eq!(request.path, expected_path);
                assert_eq!(request.headers, expected_headers);
                assert_eq!(request.payload, expected_payload);
                Ok(FixtureResponse {
                    status: 200,
                    body: br#"{"synthetic":true}"#.to_vec(),
                })
            })
            .unwrap();
        assert!(result.synthetic);
        assert_eq!(result.response, json!({"synthetic":true}));
        assert_eq!(calls.get(), 1);
    }
}
#[test]
fn all_11_write_examples_require_confirmation_and_never_retry_uncertain_outcomes() {
    let data = reviewed_examples();
    let client = OscuFixtureClient::new("fixture-app").unwrap();
    let mut writes = 0;
    for row in data["operations"]
        .as_array()
        .unwrap()
        .iter()
        .filter(|r| r["mutates"] == true)
    {
        writes += 1;
        let id = row["id"].as_str().unwrap();
        let payload = row["payload"].clone();
        let ctx = context(row);
        assert_eq!(
            client
                .invoke(id, payload.clone(), &ctx, false, &mut |_| panic!(
                    "unconfirmed effect"
                ))
                .err(),
            Some(FixtureError::ConfirmationRequired)
        );
        let outcomes: Vec<Result<FixtureResponse, ()>> = vec![
            Err(()),
            Ok(FixtureResponse {
                status: 302,
                body: br#"{"synthetic":true}"#.to_vec(),
            }),
            Ok(FixtureResponse {
                status: 400,
                body: br#"{"synthetic":true}"#.to_vec(),
            }),
            Ok(FixtureResponse {
                status: 429,
                body: br#"{"synthetic":true}"#.to_vec(),
            }),
            Ok(FixtureResponse {
                status: 500,
                body: br#"{"synthetic":true}"#.to_vec(),
            }),
            Ok(FixtureResponse {
                status: 204,
                body: vec![],
            }),
            Ok(FixtureResponse {
                status: 200,
                body: b"{truncated".to_vec(),
            }),
            Ok(FixtureResponse {
                status: 200,
                body: b"null".to_vec(),
            }),
            Ok(FixtureResponse {
                status: 200,
                body: b"[]".to_vec(),
            }),
            Ok(FixtureResponse {
                status: 200,
                body: vec![0xff],
            }),
            Ok(FixtureResponse {
                status: 200,
                body: vec![b'x'; 65_537],
            }),
        ];
        for outcome in outcomes {
            let calls = Rc::new(Cell::new(0));
            let observed = calls.clone();
            let mut once = Some(outcome);
            let result = client.invoke(id, payload.clone(), &ctx, true, &mut move |_| {
                observed.set(observed.get() + 1);
                once.take().expect("uncertain write must never be replayed")
            });
            assert_eq!(result.err(), Some(FixtureError::OutcomeUnknown), "{id}");
            assert_eq!(calls.get(), 1, "{id}");
        }
    }
    assert_eq!(writes, 11);
}
