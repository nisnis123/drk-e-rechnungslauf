# Only the two static programs are needed for the isolated local mailbox.
# Keep the runtime images free of shells and additional network utilities.
FROM axllent/mailpit:v1.35.1@sha256:1f1a10999bb1ff72519f4d2693b1e08d878dd90f3beeb6abb5ecf1889f960721 AS mailbox

FROM scratch AS mailpit
COPY --from=mailbox /mailpit /mailpit
COPY --from=mailbox /usr/share/zoneinfo /usr/share/zoneinfo
ENTRYPOINT ["/mailpit"]
HEALTHCHECK --interval=15s --start-period=10s CMD ["/mailpit", "readyz"]

# The released Caddy binary embeds older Go, x/net, zstd and OTel versions.
FROM golang:1.27.5-bookworm@sha256:d4287285014a0f2664e06158c254c19ac707abbdc2120e66cf6a5b6b6d29ed8f AS caddy
ADD --checksum=sha256:fefbe1f72b7a7e244f348c20eba377bb1e6964f51594229d2f38c49eaa2aa9a4 \
    https://codeload.github.com/caddyserver/caddy/tar.gz/refs/tags/v2.11.9 /tmp/caddy.tar.gz
WORKDIR /src
RUN tar -xzf /tmp/caddy.tar.gz --strip-components=1 && \
    go mod edit -require=github.com/klauspost/compress@v1.20.2 -require=golang.org/x/net@v0.64.0 \
        -require=go.opentelemetry.io/otel@v1.48.0 -require=go.opentelemetry.io/otel/sdk@v1.48.0 \
        -require=go.opentelemetry.io/otel/sdk/log@v1.48.0 && \
    CGO_ENABLED=0 go build -mod=mod -p 2 -trimpath \
        -ldflags="-s -w -X github.com/caddyserver/caddy/v2.CustomVersion=v2.11.9-drk.1" \
        -o /out/caddy ./cmd/caddy && go mod verify && \
    mkdir -p /out/licenses && cp LICENSE go.mod go.sum /out/licenses/ && \
    cp /usr/local/go/LICENSE /out/licenses/GO_LICENSE && \
    find /go/pkg/mod -type f \( -iname 'LICENSE*' -o -iname 'NOTICE*' -o -iname 'COPYING*' \) \
        -exec cp --parents '{}' /out/licenses/ \;

FROM scratch AS proxy
COPY --from=caddy /out/caddy /usr/bin/caddy
COPY --from=caddy /out/licenses/ /usr/share/licenses/caddy/
ENV HOME=/tmp
USER 10001:10001
ENTRYPOINT ["/usr/bin/caddy"]
