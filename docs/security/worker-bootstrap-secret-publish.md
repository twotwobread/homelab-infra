# 워커 부트스트랩 시크릿 발행: Vault → AWS Secrets Manager

## 범위와 상태

초기 운영 방식은 로컬 관리 터미널에서 필요한 때만 발행하는 것이다. Vault가 원본이고 AWS Secrets Manager는 EC2 부팅용 복제본이다. 수동 실행은 **원본 등록·교체 시점**에만 필요하다. 개별 EC2의 증설과는 무관하며, 일회용 Tailscale 가입 키를 미리 발급하거나 AWS에 저장하지 않는다.

AWS 대상 생성과 `AWSCURRENT`는 확인했지만 워커의 읽기나 Karpenter 자동 증설은 검증되지 않았다. 이 방식에서 EC2는 Vault에 로그인하지 않으며, Kubernetes의 별도 키 발급 Job도 필요 없다. 이전 PoC에서 운영에 만든 Vault 인증 마운트와 Kubernetes 서비스 계정 등은 이 변경으로 삭제하지 않는다. 의존성을 확인한 후 별도로 정리한다.

| 원본: Vault KV v2 | 필드 | AWS Secrets Manager 대상 이름 (`ap-northeast-2`) |
| --- | --- | --- |
| `worker-bootstrap/tailscale-oauth-client` | `client_id`, `client_secret` | `homelab/k3s/worker-bootstrap/tailscale-oauth-client` |
| `worker-bootstrap/k3s-agent-token` | `value` | `homelab/k3s/worker-bootstrap/k3s-agent-token` |

OAuth 권한은 `Auth Keys → Write` (`auth_keys`)와 `tag:k3s-worker`로 제한한다. `API Access Tokens` 권한은 필요 없다. K3s 값은 서버 토큰이 아닌 별도로 발급한 워커용 부트스트랩 토큰이다. 원본이 없다면 다른 값을 대신 쓰거나 임의 발급하지 않는다. 각 발급처에서 생성한 값을 먼저 Vault에 넣는다. 만료 없는 가입 토큰을 선택한 경우에는 별도로 폐기·교체 시점을 관리한다.

AWS에 두 시크릿 리소스가 이미 있다면 운영자가 할 일은 Vault의 원본 값을 등록·교체하고 발행 실행을 승인하는 것이다. **Vault에 쓰는 것만으로 AWS의 값은 바뀌지 않는다.** 에이전트가 아래 절차로 `vault kv get` → `aws secretsmanager put-secret-value`를 실행해 AWS에 새 버전을 발행한다. AWS에 이미 올바른 현재 값이 있고 이번에 AWS 값을 바꿀 이유가 없다면 발행은 생략한다.

## 실행 전 확인

- 장소: Vault HTTPS에 접근 가능한 신뢰된 노트북/WSL. `VAULT_ADDR`를 검증된 Vault 주소로 설정하고 OIDC 로그인한다. 인증서 검증은 끄지 않는다.
- Vault 발행 세션에는 `worker-bootstrap/data/tailscale-oauth-client`, `worker-bootstrap/data/k3s-agent-token`의 `read` 권한이 필요하다. 저장소의 [관리 ACL](../../auth/vault/policies/vault-admin.hcl)은 이 두 경로에만 시크릿 본문 읽기를 허용한다. 권한 있는 Vault 관리자가 **Policies → ACL Policies → `vault-admin` → Edit policy**에서 적용한다. 기존 운영 정책을 교체할 때는 제거되는 이전 PoC 권한에 의존하는 작업이 없는지 먼저 확인한다. `path { ... }`는 정책 HCL이지 웹 CLI 명령이 아니다. Git에 파일을 추가하거나 PR을 머지하는 것만으로 운영 Vault 정책이 바뀌지는 않는다.
- AWS CLI는 대상을 확인한 관리자 또는 발행 전용 세션을 쓴다. 기본 모드에는 두 이름에 대한 `secretsmanager:DescribeSecret`, `secretsmanager:PutSecretValue`만 필요하다. 신규 생성까지 승인받았을 때만 `secretsmanager:CreateSecret`을 사용한다. 발행 계정에 AWS 시크릿 본문 읽기 권한은 필요하지 않다. EC2 워커 역할은 반대로 두 대상만 읽고 쓰지 못하도록 분리한다.
- AWS에 값이 기록됐다고 해서 EC2에서 읽을 수 있는 것은 아니다. 기존 워커 역할은 이전 `tailscale-auth-key` 이름만 허용하므로 실제 대상 두 ARN에 맞춰 별도 변경이 필요하다. 두 대상의 역할 시뮬레이션에서 AWS Organizations 거부도 확인했으므로 상위 정책을 별도로 확인한다.

## 에이전트 실행 절차

1. 승인된 AWS 계정, 리전, 대상 이름, **AWS 쓰기 범위(기존 값 갱신만인지, 신규 생성도 허용인지)**를 확인한다. 실제 값은 사용자에게 채팅으로 요청하지 않는다. 아직 Vault에 원본이 없다면 사람이 신뢰된 Vault 세션에서 위 표의 필드를 등록하도록 요청하고 중단한다.
2. Vault에 기한부 OIDC 세션으로 로그인한 WSL과 유효한 AWS CLI 세션에서 실행한다. 필요한 도구는 Bash, Vault CLI, AWS CLI, Python 3이다. 세션 만료나 권한 부족이면 재로그인 또는 최소 권한 부여를 요청한다. 인증 우회나 관리자 토큰 공유로 해결하지 않는다.
3. 아래 블록은 **운영 변경 명령**이다. `TARGET_AWS_ACCOUNT`와 `VAULT_ADDR`을 확인하고 실행한다. 기본 `existing-only`는 두 AWS 대상이 모두 존재할 때만 갱신한다. 누락 대상을 만드는 것은 별도로 승인받은 경우 `PUBLISH_MODE=create-if-missing`으로 실행한다.
4. 완료 보고에는 성공·실패 단계, 대상 ARN 및 버전 ID만 남긴다. `vault kv get`이나 `aws secretsmanager get-secret-value`의 원문을 채팅·에이전트 출력에 남기지 않는다. 두 AWS 쓰기는 원자적이지 않으므로 중간에 실패하면 어느 버전까지 반영됐는지 메타데이터를 확인한 뒤 재실행한다.

```bash
set +x
set -euo pipefail
umask 077
export AWS_PAGER=''
region=ap-northeast-2
mode="${PUBLISH_MODE:-existing-only}"
case "$mode" in existing-only|create-if-missing) ;; *) echo 'Unknown publish mode' >&2; exit 1;; esac
: "${TARGET_AWS_ACCOUNT:?Set the approved AWS account ID}"
: "${VAULT_ADDR:?Set the verified Vault HTTPS address}"
[[ "$VAULT_ADDR" == https://* && -z "${VAULT_SKIP_VERIFY:-}" ]]
vault_bin="${VAULT_BIN:-$HOME/.local/bin/vault}"
actual_account=$(aws sts get-caller-identity --query Account --output text)
[[ "$actual_account" == "$TARGET_AWS_ACCOUNT" ]] || { echo 'Unexpected AWS account' >&2; exit 1; }

# 권한 제한 임시 파일만 사용한다. 시크릿 값은 명령 인자·표준 출력에 넣지 않는다.
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
keys=(tailscale-oauth-client k3s-agent-token)
declare -A operation
for key in "${keys[@]}"; do
  target="homelab/k3s/worker-bootstrap/$key"
  if aws secretsmanager describe-secret --region "$region" --secret-id "$target" \
      --query '{ARN:ARN,DeletedDate:DeletedDate}' --output json > "$tmp/target.json" 2> "$tmp/describe.error"; then
    if ! python3 -c 'import json, sys; d=json.load(sys.stdin); sys.exit(not (d.get("ARN") and d.get("DeletedDate") is None))' < "$tmp/target.json"; then
      printf 'Target is invalid or scheduled for deletion: %s\n' "$target" >&2
      exit 1
    fi
    operation[$key]=put-secret-value
  elif [[ "$mode" == create-if-missing ]] && grep -Fq 'ResourceNotFoundException' "$tmp/describe.error"; then
    operation[$key]=create-secret
  else
    printf 'Target unavailable or missing without creation approval: %s\n' "$target" >&2
    exit 1
  fi
done

read_vault() {
  local path=$1
  shift
  "$vault_bin" kv get -mount=worker-bootstrap -format=json "$path" |
    python3 -c 'import json, sys
try:
    data = json.load(sys.stdin)["data"]["data"]
    keys = sys.argv[1:]
    if not all(isinstance(data.get(k), str) and data[k].strip() for k in keys):
        raise ValueError
    json.dump({k: data[k] for k in keys}, sys.stdout)
except (ValueError, KeyError, TypeError, AttributeError):
    sys.exit("Missing or invalid required Vault fields")' "$@" > "$tmp/$path.json"
}
read_vault tailscale-oauth-client client_id client_secret
read_vault k3s-agent-token value

for key in "${keys[@]}"; do
  target="homelab/k3s/worker-bootstrap/$key"
  identifier=--secret-id
  if [[ "${operation[$key]}" == create-secret ]]; then identifier=--name; fi
  aws secretsmanager "${operation[$key]}" --region "$region" "$identifier" "$target" \
    --secret-string "file://$tmp/$key.json" --query '{ARN:ARN,VersionId:VersionId}' --output json
done
```

## 확인과 교체

1. AWS에서 출력된 ARN과 버전 ID, 각 대상의 `AWSCURRENT`를 확인한다. 값을 터미널, Git, CI 로그, 인스턴스 user data에 출력하지 않는다.
2. 후속 작업에서 기존 워커 역할을 두 시크릿 ARN의 `GetSecretValue`로 제한하고, 같은 인스턴스 프로파일을 연결한 EC2에서 Tailscale 가입 전에 두 API 호출이 성공하는지 확인한다. 원문은 출력하지 않고 다른 시크릿에 대한 읽기 거부도 확인한다. 이 테스트는 별도의 수동 조인 경로를 만들지 않는다.
3. Karpenter의 `EC2NodeClass`에 동일한 인스턴스 프로파일을 연결한다. 부트스트랩에서 단기 OAuth API 토큰과 **그 EC2 전용 일회용 Tailscale 가입 키**를 발급한 뒤 K3s에 조인한다. 시크릿 원문은 user data에 넣지 않는다. 워커 침해 시 OAuth 가입 키 발급 권한도 노출될 수 있으므로, 이 위험을 허용할 수 없다면 발급 서비스를 분리한다.
4. **발행 명령이나 CI를 다시 실행하지 않고** Pending Pod를 통해 워커 두 대를 띄워 각각 다른 키로 가입하는지, NodeClaim이 초기화되고 Pod가 실행되는지 검증한다. 수요 제거 후 EC2가 회수되고 Tailscale 노드도 정리되는지 확인한다.
5. 값을 교체할 때 먼저 Vault를 갱신하고 위 발행 절차를 재실행한다. 정상 교체는 새 부팅 확인 후 이전 자격 증명을 폐기한다. 노출된 OAuth 자격 증명은 즉시 폐기하고 새로 발급한다. AWS 버전 전환만으로 이미 배포된 자격 증명이 폐기되지는 않는다.

나중에 GitHub Actions로 옮기려면 동일한 Vault→AWS 발행 절차를 보호된 배포/수동 동기화 워크플로로 실행한다. 러너에서 Vault까지 사설 접근이 필요하지만, K8s API를 공개하거나 Argo CD가 비밀값을 읽도록 할 필요는 없다.

## 검증 기록

셸 구문과 모의 CLI로 기존 두 대상 갱신, 기본 모드에서 대상 하나가 누락된 경우 쓰기 중단, 생성 허용 모드에서 누락 대상만 생성, 삭제 예정·권한 거부·계정 불일치·원본 필드 누락 시 쓰기 중단을 확인했다.

2026-12-01 원본 준비: minipc K3s에서 별도 워커용 부트스트랩 토큰을 `--ttl 0`으로 생성하고 만료 필드가 없음을 확인했다. `worker-bootstrap/k3s-agent-token`의 `value` 필드에 저장했다. `worker-bootstrap/tailscale-oauth-client`에도 `client_id`, `client_secret`을 등록했다. 두 경로의 Vault KV 버전 `1`을 메타데이터로 확인했다.

2026-12-01 AWS 발행: 노트북 WSL의 OIDC Vault 세션과 AWS CLI로 승인된 `create-if-missing` 모드를 실행했다. 서울 리전의 두 대상을 신규 생성하고 반환된 버전이 모두 `AWSCURRENT`인지 메타데이터로 확인했다. 워커 역할로 실제 읽기, Tailscale 키 발급, Karpenter를 통한 K3s 조인은 수행하지 않았다.
