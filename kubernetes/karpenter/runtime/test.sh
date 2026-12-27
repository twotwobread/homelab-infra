#!/usr/bin/env bash
# Local linux/amd64 lab only. Never mount the workspace or operator credentials.
set -euo pipefail
cd "$(dirname "$0")"
lab=$(mktemp -d)
trap 'rm -rf "$lab"' EXIT
target=${1:-minimal}
case "$target" in
  minimal) image=ka-runtime:phase1-minimal ;;
  slim) image=ka-runtime:phase1 ;;
  *) echo 'expected minimal or slim' >&2; exit 2 ;;
esac
upstream=$(awk '$1=="FROM" && $4=="upstream" {print $2}' Dockerfile)
docker build --platform linux/amd64 --target "$target" -t "$image" - < Dockerfile
id=$(docker create "$upstream")
docker cp "$id:/ko-app/controller" "$lab/controller" || { docker rm "$id"; exit 1; }
docker rm "$id" >/dev/null
id=$(docker create "$image")
docker cp "$id:/ko-app/controller" "$lab/candidate" || { docker rm "$id"; exit 1; }
docker rm "$id" >/dev/null
cmp "$lab/controller" "$lab/candidate"
echo 'PASS unchanged controller'
run=(docker run --rm --read-only --cap-drop ALL --security-opt no-new-privileges --network none)
"${run[@]}" "$image" --help > /dev/null 2>&1
"${run[@]}" --entrypoint /bin/sh "$image" -ec 'test ! -w /opt/aws/aws_signing_helper'
cp probe.go "$lab/"
cd "$lab"
go mod init example.invalid/ka-probe
# Use the versions in the actual upstream controller, not the latest SDK.
go version -m controller > modules
for path in github.com/aws/aws-sdk-go-v2{,/config,/credentials}; do
  v=$(awk -v p="$path" '$1=="dep" && $2==p {print $3}' modules)
  [[ $v == v* ]]
  go mod edit -require="$path@$v"
done
go mod tidy
CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -o probe .
printf '[default]\nregion = ap-northeast-2\ncredential_process = /probe fixture\n' > config
chmod 0555 probe
chmod 0444 config
"${run[@]}" --entrypoint /probe -v "$lab/probe:/probe:ro" -v "$lab/config:/etc/aws/config:ro" \
  -e AWS_CONFIG_FILE=/etc/aws/config -e AWS_EC2_METADATA_DISABLED=true "$image"
