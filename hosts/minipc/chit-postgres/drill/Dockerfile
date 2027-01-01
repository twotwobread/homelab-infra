FROM postgres:16-alpine AS drill
RUN apk add --no-cache openssl pgbackrest
COPY --chmod=0755 goose /usr/local/bin/goose
RUN echo '8b3eee9845cd87d827ba1abddb85235fb3684f9fb1666426f647ddd12fd29efe  /usr/local/bin/goose' | sha256sum -c - && goose -version
FROM chit-minio:latest AS storage
FROM chit-minio-init:latest AS client
FROM drill AS s3
COPY --from=storage /usr/local/bin/minio /usr/local/bin/minio
COPY --from=client /usr/local/bin/mc /usr/local/bin/mc
