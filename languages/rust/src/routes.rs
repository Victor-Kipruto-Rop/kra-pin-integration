//! Common protected route registration for the normal server and isolated test harness.
use axum::{Router, handler::Handler, routing::post};
pub fn register<S, H, T>(router: Router<S>, handler: H) -> Router<S>
where
    S: Clone + Send + Sync + 'static,
    H: Handler<T, S>,
    T: 'static,
{
    router.route("/v1/kra/{service}", post(handler))
}
