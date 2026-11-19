# Official community images are unavailable; build the upstream security release.
# https://github.com/minio/minio/releases/tag/RELEASE.2025-10-15T17-29-55Z
FROM golang:1.26-bookworm AS build
ARG MINIO_RELEASE=RELEASE.2025-10-15T17-29-55Z
RUN git clone --depth 1 --branch "${MINIO_RELEASE}" https://github.com/minio/minio.git /src/minio
WORKDIR /src/minio
RUN CGO_ENABLED=0 go build -trimpath -o /out/minio .

# Build upstream MinIO client (mc), ghim theo release để thời gian build và hành vi ổn định.
# https://github.com/minio/mc/releases/tag/RELEASE.2025-08-13T08-35-41Z
ARG MC_RELEASE=RELEASE.2025-08-13T08-35-41Z
RUN git clone --depth 1 --branch "${MC_RELEASE}" https://github.com/minio/mc.git /src/mc \
    && cd /src/mc \
    && CGO_ENABLED=0 go build -trimpath -o /out/mc .

FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --uid 10001 --user-group minio \
    && mkdir /data && chown minio:minio /data
COPY --from=build /out/minio /usr/local/bin/minio
COPY --from=build /out/minio /usr/bin/minio
COPY --from=build /out/mc /usr/local/bin/mc
COPY --from=build /out/mc /usr/bin/mc
COPY --from=build /src/minio/LICENSE /usr/share/licenses/minio/LICENSE
ENV HOME=/tmp
USER minio
EXPOSE 9000 9001
ENTRYPOINT ["minio"]
CMD ["server", "/data", "--console-address", ":9001"]
