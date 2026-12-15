# Retain MySQL LTS. Rebuild the privilege dropper with a patched Go toolchain;
# mysql-shell and its separate Python/OpenSSL bundle are not used by this app.
FROM golang:1.27.2-alpine AS gosu
ADD --checksum=sha256:cd9719b775dbfedae53923c9b0dc792b66d42c51e0b36652ed6f747fbadc0164 \
    https://codeload.github.com/tianon/gosu/tar.gz/refs/tags/1.19 /tmp/gosu.tar.gz
RUN mkdir /src && tar -xzf /tmp/gosu.tar.gz --strip-components=1 -C /src
WORKDIR /src
RUN CGO_ENABLED=0 go test -mod=readonly ./... && \
    CGO_ENABLED=0 go build -mod=readonly -trimpath -ldflags="-s -w" -o /gosu .

FROM mysql:8.4.11
RUN microdnf remove -y mysql-shell && microdnf update -y && microdnf clean all
COPY --from=gosu /gosu /usr/local/bin/gosu
COPY --from=gosu /src/LICENSE /usr/share/licenses/gosu/LICENSE
RUN gosu nobody true
