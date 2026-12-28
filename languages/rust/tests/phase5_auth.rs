//! Phase 5 verifies only the existing pre-issued synthetic app/context boundary.
//! OSCU fixtures have no OAuth, token acquisition, token lifetime or refresh API.
use kra_proxy::oscu::{FixtureError, FixtureResponse, OscuFixtureClient, inventory};
use serde_json::json;
use std::{cell::Cell, collections::BTreeMap, rc::Rc};

fn context(headers: &[String]) -> BTreeMap<String, String> {
    headers
        .iter()
        .filter(|h| h.as_str() != "apigee_app_id")
        .map(|h| (h.clone(), "fixture-context".to_owned()))
        .collect()
}

#[test]
fn injected_tokens_and_malformed_app_context_never_reach_transport() {
    let too_long = "x".repeat(1025);
    for bad in [
        "",
        " ",
        "\t",
        "\r\n",
        "\0",
        "non-ascii-é",
        too_long.as_str(),
    ] {
        assert_eq!(
            OscuFixtureClient::new(bad).err(),
            Some(FixtureError::InvalidContext)
        );
    }
    let client = OscuFixtureClient::new("fixture-app").unwrap();
    for op in inventory().unwrap() {
        let ctx = context(&op.headers);
        // No bearer token is supported: even syntactically plausible tokens
        // and expiration/refresh metadata must fail as unknown context.
        for name in [
            "Authorization",
            "authorization",
            "access_token",
            "refresh_token",
            "expires_in",
            "token_type",
            "Cookie",
            "apigee_app_id",
            "APIGEE_APP_ID",
        ] {
            for value in ["Bearer fixture-token", "malformed\r\nsecret"] {
                let mut altered = ctx.clone();
                altered.insert(name.into(), value.into());
                assert_eq!(
                    client
                        .invoke(&op.id, json!({}), &altered, true, &mut |_| panic!(
                            "invalid context reached effect"
                        ))
                        .err(),
                    Some(FixtureError::InvalidContext)
                );
            }
        }
        for header in ctx.keys() {
            let mut missing = ctx.clone();
            missing.remove(header);
            assert_eq!(
                client
                    .invoke(&op.id, json!({}), &missing, true, &mut |_| panic!(
                        "missing context reached effect"
                    ))
                    .err(),
                Some(FixtureError::InvalidContext)
            );
            for bad in [
                "",
                " ",
                "\t",
                "\r\n",
                "\0",
                "non-ascii-é",
                too_long.as_str(),
            ] {
                let mut malformed = ctx.clone();
                malformed.insert(header.clone(), bad.into());
                assert_eq!(
                    client
                        .invoke(&op.id, json!({}), &malformed, true, &mut |_| panic!(
                            "malformed context reached effect"
                        ))
                        .err(),
                    Some(FixtureError::InvalidContext)
                );
            }
        }
    }
}

#[test]
fn preissued_context_only_401_or_transport_failure_never_refreshes_or_replays() {
    let client = OscuFixtureClient::new("fixture-app").unwrap();
    for op in inventory().unwrap() {
        let ctx = context(&op.headers);
        for unauthorized in [true, false] {
            let count = Rc::new(Cell::new(0));
            let observed = count.clone();
            let mut expected = ctx.clone();
            expected.extend([
                ("apigee_app_id".into(), "fixture-app".into()),
                ("Accept".into(), "application/json".into()),
                ("Content-Type".into(), "application/json".into()),
            ]);
            let result = client.invoke(
                &op.id,
                json!({"fixture":true}),
                &ctx,
                true,
                &mut move |request| {
                    observed.set(observed.get() + 1);
                    // Exact context-only header map: no generated bearer token,
                    // cookie, refresh or expiry metadata and no credential exchange.
                    assert_eq!(request.headers, expected);
                    if unauthorized {
                        Ok(FixtureResponse {
                            status: 401,
                            body:
                                br#"{"error":"fixture-token-expired","secret":"synthetic-marker"}"#
                                    .to_vec(),
                        })
                    } else {
                        Err(())
                    }
                },
            );
            let expected_error = if op.mutates {
                FixtureError::OutcomeUnknown
            } else if unauthorized {
                FixtureError::FixtureRejected
            } else {
                FixtureError::FixtureTransportFailed
            };
            assert_eq!(result.err(), Some(expected_error));
            assert_eq!(count.get(), 1, "{}", op.id);
        }
    }
}
