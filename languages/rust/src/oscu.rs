//! Independent, offline OSCU inventory and fixture dispatcher.
//!
//! The documented inventory is not a verified request/response contract. All
//! inputs and responses must be synthetic; a successful fixture is never proof
//! of submission or KRA acceptance. There is no HTTP client or OAuth flow.
use serde_json::Value;
use std::collections::{BTreeMap, HashSet};

const MANIFEST: &str = include_str!("etims_oscu_endpoints.json");
const MAX_BODY: usize = 65_536;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Operation {
    pub id: String,
    pub method: String,
    pub path: String,
    pub headers: Vec<String>,
    pub mutates: bool,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum FixtureError {
    InvalidInventory,
    UnknownOperation,
    InvalidPayload,
    ConfirmationRequired,
    InvalidContext,
    OutcomeUnknown,
    FixtureTransportFailed,
    FixtureRejected,
    InvalidFixtureResponse,
}

impl FixtureError {
    pub fn outcome_unknown(&self) -> bool {
        matches!(self, Self::OutcomeUnknown)
    }
}

/// Return packaged operation metadata, not verified upstream contracts.
pub fn inventory() -> Result<Vec<Operation>, FixtureError> {
    let data: Value = serde_json::from_str(MANIFEST).map_err(|_| FixtureError::InvalidInventory)?;
    let rows = data["operations"]
        .as_array()
        .ok_or(FixtureError::InvalidInventory)?;
    let mut ids = HashSet::new();
    let mut operations = Vec::new();
    for row in rows {
        let id = row["id"].as_str().ok_or(FixtureError::InvalidInventory)?;
        let path = row["path"].as_str().ok_or(FixtureError::InvalidInventory)?;
        let method = row["method"]
            .as_str()
            .ok_or(FixtureError::InvalidInventory)?;
        if !ids.insert(id) || method != "POST" || !path.starts_with('/') || path.starts_with("//") {
            return Err(FixtureError::InvalidInventory);
        }
        let headers = row["headers"]
            .as_array()
            .ok_or(FixtureError::InvalidInventory)?
            .iter()
            .map(|v| {
                v.as_str()
                    .map(str::to_owned)
                    .ok_or(FixtureError::InvalidInventory)
            })
            .collect::<Result<Vec<_>, _>>()?;
        let mutates = row["mutates"]
            .as_bool()
            .ok_or(FixtureError::InvalidInventory)?;
        operations.push(Operation {
            id: id.into(),
            method: method.into(),
            path: path.into(),
            headers,
            mutates,
        });
    }
    if operations.len() != 23 {
        return Err(FixtureError::InvalidInventory);
    }
    Ok(operations)
}

/// An operation descriptor for a fixture closure, never a real HTTP request.
/// Avoid logging it: header and payload values are not redacted.
pub struct FixtureRequest {
    pub method: String,
    pub path: String,
    pub headers: BTreeMap<String, String>,
    pub payload: Value,
}

pub struct FixtureResponse {
    pub status: u16,
    pub body: Vec<u8>,
}

/// A closure must supply synthetic responses; no default is provided, and the
/// SDK never constructs a network client. Errors do not relay fixture content.
pub type FixtureTransport = dyn FnMut(FixtureRequest) -> Result<FixtureResponse, ()>;

pub struct FixtureOutcome {
    pub synthetic: bool,
    pub response: Value,
}

fn valid_header(value: &str) -> bool {
    !value.trim().is_empty()
        && value.len() <= 1024
        && value.bytes().all(|b| (32..=126).contains(&b))
}

pub struct OscuFixtureClient {
    app_id: String,
    operations: Vec<Operation>,
}
impl OscuFixtureClient {
    pub fn new(app_id: &str) -> Result<Self, FixtureError> {
        if !valid_header(app_id) {
            return Err(FixtureError::InvalidContext);
        }
        Ok(Self {
            app_id: app_id.into(),
            operations: inventory()?,
        })
    }

    pub fn invoke(
        &self,
        operation_id: &str,
        payload: Value,
        context: &BTreeMap<String, String>,
        confirm_mutation: bool,
        fixture: &mut FixtureTransport,
    ) -> Result<FixtureOutcome, FixtureError> {
        let op = self
            .operations
            .iter()
            .find(|op| op.id == operation_id)
            .ok_or(FixtureError::UnknownOperation)?;
        if !payload.is_object()
            || serde_json::to_vec(&payload)
                .map_err(|_| FixtureError::InvalidPayload)?
                .len()
                > MAX_BODY
        {
            return Err(FixtureError::InvalidPayload);
        }
        if op.mutates && !confirm_mutation {
            return Err(FixtureError::ConfirmationRequired);
        }
        // Only documented context header names are accepted. App ID cannot be overridden.
        if context
            .keys()
            .any(|name| name == "apigee_app_id" || !op.headers.contains(name))
        {
            return Err(FixtureError::InvalidContext);
        }
        let mut headers = BTreeMap::from([
            ("apigee_app_id".into(), self.app_id.clone()),
            ("Accept".into(), "application/json".into()),
            ("Content-Type".into(), "application/json".into()),
        ]);
        for name in &op.headers {
            if name == "apigee_app_id" {
                continue;
            }
            let value = context
                .get(name)
                .filter(|v| valid_header(v))
                .ok_or(FixtureError::InvalidContext)?;
            headers.insert(name.clone(), value.clone());
        }
        let fail = |read_error| {
            if op.mutates {
                FixtureError::OutcomeUnknown
            } else {
                read_error
            }
        };
        // No automatic re-invocation: transport failures and uncertain mutation
        // outcomes require a caller-managed reconciliation decision.
        let response = fixture(FixtureRequest {
            method: op.method.clone(),
            path: op.path.clone(),
            headers,
            payload,
        })
        .map_err(|_| fail(FixtureError::FixtureTransportFailed))?;
        if !(200..300).contains(&response.status) {
            return Err(fail(FixtureError::FixtureRejected));
        }
        if response.body.is_empty() || response.body.len() > MAX_BODY {
            return Err(fail(FixtureError::InvalidFixtureResponse));
        }
        let response: Value = serde_json::from_slice(&response.body)
            .map_err(|_| fail(FixtureError::InvalidFixtureResponse))?;
        if !response.is_object() {
            return Err(fail(FixtureError::InvalidFixtureResponse));
        }
        Ok(FixtureOutcome {
            synthetic: true,
            response,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    fn tenant() -> BTreeMap<String, String> {
        BTreeMap::from([
            ("tin".into(), "fixture-tin".into()),
            ("bhfId".into(), "fixture-branch".into()),
            ("cmcKey".into(), "fixture-key".into()),
        ])
    }
    fn ok() -> FixtureResponse {
        FixtureResponse {
            status: 200,
            body: br#"{"synthetic":true}"#.to_vec(),
        }
    }

    #[test]
    fn inventory_and_all_operations_accept_documented_context() {
        let operations = inventory().unwrap();
        assert_eq!(operations.len(), 23);
        assert_eq!(operations.iter().filter(|x| x.mutates).count(), 11);
        let client = OscuFixtureClient::new("fixture-app").unwrap();
        for op in operations {
            let context = if op.id == "oscu-initialization" {
                BTreeMap::new()
            } else {
                tenant()
            };
            let path = op.path.clone();
            let output = client
                .invoke(
                    &op.id,
                    json!({"fixture":true}),
                    &context,
                    true,
                    &mut move |req| {
                        assert_eq!(req.method, "POST");
                        assert_eq!(req.path, path);
                        assert_eq!(req.headers.get("apigee_app_id").unwrap(), "fixture-app");
                        assert_eq!(req.payload, json!({"fixture":true}));
                        Ok(ok())
                    },
                )
                .unwrap();
            assert!(output.synthetic);
        }
    }

    #[test]
    fn invalid_inputs_never_invoke_fixture() {
        let client = OscuFixtureClient::new("fixture-app").unwrap();
        let mut transport =
            |_| -> Result<FixtureResponse, ()> { panic!("must reject before transport") };
        assert_eq!(
            client
                .invoke("save-item", json!({}), &tenant(), false, &mut transport)
                .err(),
            Some(FixtureError::ConfirmationRequired)
        );
        assert_eq!(
            client
                .invoke(
                    "save-item",
                    json!({}),
                    &BTreeMap::new(),
                    true,
                    &mut transport
                )
                .err(),
            Some(FixtureError::InvalidContext)
        );
        assert_eq!(
            client
                .invoke("bad", json!({}), &tenant(), true, &mut transport)
                .err(),
            Some(FixtureError::UnknownOperation)
        );
        assert_eq!(
            client
                .invoke("branch-list", json!(null), &tenant(), false, &mut transport)
                .err(),
            Some(FixtureError::InvalidPayload)
        );
        let mut context = tenant();
        context.insert("apigee_app_id".into(), "override".into());
        assert_eq!(
            client
                .invoke("branch-list", json!({}), &context, false, &mut transport)
                .err(),
            Some(FixtureError::InvalidContext)
        );
        context = tenant();
        context.insert("tin".into(), "x\r\ny".into());
        assert_eq!(
            client
                .invoke("branch-list", json!({}), &context, false, &mut transport)
                .err(),
            Some(FixtureError::InvalidContext)
        );
    }

    #[test]
    fn unconfirmed_mutation_responses_are_unknown_and_never_retried() {
        use std::{cell::Cell, rc::Rc};
        let client = OscuFixtureClient::new("fixture-app").unwrap();
        let cases: Vec<Result<FixtureResponse, ()>> = vec![
            Err(()),
            Ok(FixtureResponse {
                status: 302,
                body: vec![],
            }),
            Ok(FixtureResponse {
                status: 401,
                body: vec![],
            }),
            Ok(FixtureResponse {
                status: 500,
                body: vec![],
            }),
            Ok(FixtureResponse {
                status: 204,
                body: vec![],
            }),
            Ok(FixtureResponse {
                status: 200,
                body: b"malformed".to_vec(),
            }),
            Ok(FixtureResponse {
                status: 200,
                body: b"null".to_vec(),
            }),
            Ok(FixtureResponse {
                status: 200,
                body: vec![b'x'; MAX_BODY + 1],
            }),
        ];
        for case in cases {
            let calls = Rc::new(Cell::new(0));
            let observed = calls.clone();
            let mut response = Some(case);
            let result = client.invoke("save-item", json!({}), &tenant(), true, &mut move |_| {
                observed.set(observed.get() + 1);
                response.take().unwrap()
            });
            assert!(result.err().unwrap().outcome_unknown());
            assert_eq!(calls.get(), 1);
        }
    }

    #[test]
    fn read_failures_are_not_uncertain_mutations() {
        let client = OscuFixtureClient::new("fixture-app").unwrap();
        let result = client.invoke("branch-list", json!({}), &tenant(), false, &mut |_| Err(()));
        assert_eq!(result.err(), Some(FixtureError::FixtureTransportFailed));
    }
}
