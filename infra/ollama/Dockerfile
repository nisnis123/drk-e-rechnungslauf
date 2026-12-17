FROM ollama/ollama:0.40.6@sha256:265409e1d931028a8f7d5a32bcbafddd7bffbc6cc629d77efe9560adf692a5e7 AS engines
FROM golang:1.27.5-bookworm@sha256:d4287285014a0f2664e06158c254c19ac707abbdc2120e66cf6a5b6b6d29ed8f AS build
ENV GOMAXPROCS=2 CGO_ENABLED=1
ADD --checksum=sha256:5adad63f326e5a3911d5248e923ac03def72b6ba5ba80fe1c6089cf26b9291c3 https://codeload.github.com/ollama/ollama/tar.gz/refs/tags/v0.40.6 /tmp/source.tar.gz
RUN mkdir /src && tar -xzf /tmp/source.tar.gz --strip-components=1 -C /src
WORKDIR /src
# Reviewed security updates are resolved once and pinned by Go module checksums.
COPY go.mod go.sum ./
RUN go mod download && go mod verify
RUN go test -p 2 ./api ./envconfig ./parser ./template ./server
RUN go build -p 2 -trimpath -buildmode=pie -ldflags='-s -w -X github.com/ollama/ollama/version.Version=0.40.6-drk.2' -o /out/ollama .
RUN mkdir -p /out/licenses && cp LICENSE /out/licenses/OLLAMA_LICENSE && cp /usr/local/go/LICENSE /out/licenses/GO_LICENSE && \
    cp go.mod go.sum /out/licenses/ && \
    find /go/pkg/mod -type f \( -iname 'LICENSE*' -o -iname 'NOTICE*' -o -iname 'COPYING*' \) -exec cp --parents '{}' /out/licenses/ \;

FROM ubuntu:24.04
RUN apt-get update && apt-get upgrade -y --no-install-recommends && apt-get install -y --no-install-recommends ca-certificates libgomp1 libopenblas0 && rm -rf /var/lib/apt/lists/*
COPY --from=build /out/ollama /usr/bin/ollama
COPY --from=build /out/licenses /usr/share/licenses/ollama
# CPU-only distribution: the official, version-matched inference libraries.
# No CUDA/JetPack binaries, cloud credentials or shell-access endpoint.
COPY --from=engines /usr/lib/ollama/lib*.so* /usr/lib/ollama/
COPY --from=engines /usr/lib/ollama/llama-server /usr/lib/ollama/llama-quantize /usr/lib/ollama/*LICENSE /usr/lib/ollama/
ENV OLLAMA_HOST=0.0.0.0:11434 OLLAMA_NO_CLOUD=1
EXPOSE 11434
ENTRYPOINT ["/usr/bin/ollama"]
CMD ["serve"]
