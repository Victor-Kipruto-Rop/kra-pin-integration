FROM rust:1.89.0-bookworm AS builder
WORKDIR /build
COPY Cargo.toml Cargo.lock ./
COPY src ./src
RUN cargo build --release --locked
FROM debian:bookworm-slim
WORKDIR /app
COPY --from=builder /build/target/release/kra-proxy /app/kra-proxy
USER 65534:65534
ENV HOST=0.0.0.0 PORT=8000
EXPOSE 8000
ENTRYPOINT ["/app/kra-proxy"]
