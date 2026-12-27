# Phase 1 lab: linux/amd64 only. No credential material in the build context.
# Official Karpenter 1.15.5. This lab target does not change the live Helm release.
FROM public.ecr.aws/karpenter/controller@sha256:f8c377b7751124bc1cbddf715d20d3b944e9b79f7bec67be677891e6b2ac1faa AS upstream
FROM debian:bookworm-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c AS slim
ARG TARGETARCH
RUN test "$TARGETARCH" = amd64 && test -x /bin/sh
COPY --from=upstream /ko-app/controller /ko-app/controller
COPY --from=upstream /etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem /etc/ssl/certs/ca-certificates.crt
ADD --checksum=sha256:f11193c03ec71aec6f0f7523b734ba8d439f7c85dc09fa77011ea5e67ae33061 --chmod=0555 https://rolesanywhere.amazonaws.com/releases/1.8.7/X86_64/Linux/Amzn2023/aws_signing_helper /opt/aws/aws_signing_helper
USER 65532:65532
RUN test -s /etc/ssl/certs/ca-certificates.crt && /opt/aws/aws_signing_helper version
ENTRYPOINT ["/ko-app/controller"]

# Retain package provenance so a smaller filesystem does not hide libc/dash from scanners.
FROM slim AS metadata
USER 0
RUN dpkg-query -s libc6 dash > /status && cp -L /etc/os-release /os-release

FROM scratch AS minimal
COPY --from=metadata /status /var/lib/dpkg/status
COPY --from=metadata /os-release /etc/os-release
COPY --from=slim /etc/debian_version /etc/debian_version
COPY --from=slim /usr/share/doc/libc6/copyright /usr/share/doc/libc6/copyright
COPY --from=slim /usr/share/doc/dash/copyright /usr/share/doc/dash/copyright
COPY --from=slim /lib/x86_64-linux-gnu/ld-linux-x86-64.so.2 /lib64/ld-linux-x86-64.so.2
COPY --from=slim /lib/x86_64-linux-gnu/libc.so.6 /lib/x86_64-linux-gnu/libresolv.so.2 /lib/x86_64-linux-gnu/
COPY --from=slim /bin/dash /bin/sh
COPY --from=slim /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/ca-certificates.crt
COPY --from=slim /opt/aws/aws_signing_helper /opt/aws/aws_signing_helper
COPY --from=slim /ko-app/controller /ko-app/controller
ENV PATH=/bin:/opt/aws
USER 65532:65532
ENTRYPOINT ["/ko-app/controller"]
