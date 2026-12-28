FROM rust:1.100.1-alpine3.25@sha256:1906bb6dd3d6de828a5b0707f06fb35c1f1de4e79c3bceb0193df54e7caa6d32 AS builder
RUN apk add --no-cache 'busybox>=1.38.0-r12' 'busybox-binsh>=1.38.0-r12' 'ssl_client>=1.38.0-r12'
WORKDIR /build
COPY Cargo.toml Cargo.lock ./
COPY src ./src
RUN set -eu; RUSTFLAGS='-C target-feature=+crt-static' cargo build --release --locked --bin kra-proxy; \
    readelf -l target/release/kra-proxy > /tmp/kra-elf-programs; \
    readelf -d target/release/kra-proxy > /tmp/kra-elf-dynamic; \
    if grep -q INTERP /tmp/kra-elf-programs || grep -q NEEDED /tmp/kra-elf-dynamic; then echo 'Rust binary has dynamic dependencies'; exit 1; fi
FROM gcr.io/distroless/static-debian12:nonroot@sha256:afa5c872c891853ca7fcf1f12c3edb23f7eeef36189728842dd51042ff57f7ab
COPY --from=builder /build/target/release/kra-proxy /app/kra-proxy
USER 65532:65532
ENV HOST=0.0.0.0 PORT=8000
EXPOSE 8000
ENTRYPOINT ["/app/kra-proxy"]
