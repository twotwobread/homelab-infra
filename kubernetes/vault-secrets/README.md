# Chit 운영 시크릿 공급

모든 명령은 이 디렉터리에서 실행한다. 로컬 검사에는 Helm 3, kubectl, Python 3, PyYAML, jsonschema, curl과 sha256sum이 필요하다. 운영 절차는 독립 검증과 대상별 승인 후 담당자가 실행한다.

| ID | 공급 계약 |
| --- | --- |
| operator | 공식 VSO chart 1.0.1, release `vso`, namespace `vault-secrets-operator-system`. 클라이언트 토큰 캐시는 메모리 전용 |
| auth | `chit-prod`의 `chit-api-sync`, `chit-ghcr-sync`가 각각 600초 TokenRequest JWT로 `auth/homelab-k8s/login` 인증. 외부 Vault가 로그인 JWT 자체로 K3s TokenReview 수행 |
| policy | KV v2 `homelab-chit`. SA마다 동명의 Vault role과 policy 하나, 해당 data 경로 하나에 read. 기본 정책 없이 60초 비갱신 batch 토큰 |
| sync | `prod/api` → `chit-api-runtime`에 `DATABASE_URL`, `AUTH_TOKEN_SECRET`. `prod/ghcr`의 `username`, `token` → `chit-ghcr-pull`의 `.dockerconfigjson`. 템플릿 외 원본 필드와 `_raw` 제외 |

## 로컬 검사

`./operator.sh render`는 [공식 Helm 저장소](https://helm.releases.hashicorp.com)의 고정 아카이브 SHA-256을 확인하고 CRD를 포함한 YAML을 출력한다. `kubectl kustomize sync`는 공급 리소스를 렌더링한다. `PYTHONDONTWRITEBYTECODE=1 python3 test_local.py`는 두 렌더, CRD 스키마, 신원 경계, 가상 입력의 템플릿 및 공급 계약을 검사한다. Helm 경로는 `HELM`으로 지정할 수 있다.

## 1. 운영자 설치와 신원 준비

운영 shell에서 `KUBE_CONTEXT`에 승인한 context 이름을 export한다. 아래 조회에서 API 서버와 두 namespace의 소유자를 확인한다. `chit-prod`는 앱 운영자가 사전에 마련한다. 기존 VSO release, CRD, 동명 리소스, 목적지 Secret의 소유자와 앱 상태를 확인한다. 기존 설치·Secret과 충돌하면 인수 또는 이관 계획을 합의하고 진행한다. VSO는 여러 namespace의 Secret, TokenRequest, 워크로드 patch를 다루는 클러스터 권한을 가진다. VSO CR 쓰기와 chit-prod에서 Pod/Deployment 생성·변경 및 sync SA 대리 사용을 신뢰하는 운영자로 제한한다.

```sh
kubectl config get-contexts "${KUBE_CONTEXT:?}"
k() { kubectl --context "$KUBE_CONTEXT" "$@"; }
k cluster-info
k get ns chit-prod vault-secrets-operator-system
"${HELM:-helm}" list --kube-context "$KUBE_CONTEXT" -A
k get crd -o name | grep secrets.hashicorp.com
k -n chit-prod get secret chit-api-runtime chit-ghcr-pull --ignore-not-found -o name
```

차트의 `controller.nodeSelector` 설정으로 manager Deployment, CRD 업그레이드 및 삭제 전 정리 hook Job을 `kubernetes.io/hostname=minipc`인 단일 노드에만 배치한다. MiniPC 장애로 manager가 중단되면 다른 노드로 자동 전환되지 않아 Vault 변경 사항이 Kubernetes Secret에 동기화되지 않는다. MiniPC에 스케줄링할 수 없는 동안에는 두 hook Job도 실행될 수 없어 업그레이드와 삭제가 지연될 수 있다. 기존 Secret에는 마지막으로 동기화한 값이 남는다. 배치 제약을 롤백하려면 이 변경을 되돌린 버전에서 대상 context와 namespace를 확인하고 승인 후 `./operator.sh install`을 다시 실행한다. 재배치된 manager의 Ready 상태와 Vault 동기화 재개를 확인한다.

최초에 전용 operator namespace가 없으면 install이 생성한다. 다음은 클러스터 공유 CRD·RBAC와 manager를 설치하고 제한된 두 SA를 만든다. manager Pod에만 `100.64.29.60 nika.tail132c0e.ts.net`을 매핑한다. VaultConnection은 HTTPS 이름과 시스템 CA로 서버를 검증한다. 전용 SA에는 Pod token 자동 마운트를 끄며 TokenReview create만 추가한다.

```sh
./operator.sh install
k -n vault-secrets-operator-system get deploy,pods
k apply --dry-run=server -f sync/identities.yaml
k apply -f sync/identities.yaml
```

## 2. K3s audience와 전용 Vault mount

승인된 K3s TLS API origin을 `K3S_API`, 해당 서버 CA PEM 파일의 절대 경로를 `K3S_CA`로 export한다. Vault 호스트에서도 같은 주소와 CA로 API에 도달해야 한다. 두 role과 VaultAuth가 지정한 API audience는 `https://kubernetes.default.svc.cluster.local`이다. API 서버 설정과 대조한 뒤 `python3 review-jwt.py`를 실행한다. 각 SA가 **자기 JWT**를 TLS 요청의 bearer 및 TokenReview 대상으로 제시하여 HTTP 201, authenticated, 해당 audience, 정확한 namespace/SA 이름을 모두 확인한다. JWT는 메모리에서만 다룬다. 두 건이 모두 통과해야 진행한다. API audience가 다르면 role JSON, VaultAuth, 검사기의 audience를 같은 값으로 변경하고 재검증한다. K3s 및 Vault audit에서 로그인/TokenReview 본문이 평문 기록되지 않는지 확인한다. [Vault Kubernetes auth](https://developer.hashicorp.com/vault/docs/auth/kubernetes)

Vault CLI는 승인된 운영자 세션에서 `VAULT_ADDR=https://nika.tail132c0e.ts.net:8200`을 export하고 시스템 CA 검증을 사용한다. TLS 우회, 셸 추적, CLI 디버그 및 HTTP 본문 로깅은 끈다. 아래 목록은 mount 이름·종류·옵션과 role/policy 소유권 대조용이다. 조회 오류 시 중단한다. **최초 생성 전** 두 mount 이름과 두 policy 이름이 비어 있는지 확인한다. 재실행은 이전 설치 기록과 일치하는 전용 객체에만 허용한다. 이름이 같은 타 소유 객체, 기존 공용 auth, 기본 kv/secret mount는 변경 대상에서 제외한다.

```sh
vault status
vault auth list -detailed
vault secrets list -detailed
vault policy list
```

아래 enable 두 줄은 해당 mount가 없는 경우 각각 한 번만 실행한다. 기존 전용 mount는 auth type kubernetes, secrets type kv 및 version=2를 확인하고 enable을 건너뛴다.

```sh
vault auth enable -path=homelab-k8s kubernetes
vault secrets enable -path=homelab-chit -version=2 kv
```

전용 auth config와 ACL은 아래 블록으로 같은 입력을 재적용할 수 있다. config의 빈 reviewer 값과 로컬 SA 기본값 차단으로 클라이언트 JWT를 사용한다. 발급 role을 수정하기 전에 기존 전용 role의 추가 바인딩, namespace selector, identity 별도 권한이 없는지 확인한다. 새 mount에서 생성한 전용 role만 이 절차로 관리한다.

```sh
(
  set -eu
  vault write auth/homelab-k8s/config kubernetes_host="${K3S_API:?}" \
    kubernetes_ca_cert=@"${K3S_CA:?}" disable_local_ca_jwt=true token_reviewer_jwt=""
  for scope in api ghcr; do
    name="chit-$scope-sync"
    vault policy write "$name" "vault/$name.hcl"
    vault write "auth/homelab-k8s/role/$name" @"vault/$name.json"
    vault policy read "$name"
    vault read "auth/homelab-k8s/role/$name"
  done
)
vault read -field=kubernetes_host auth/homelab-k8s/config
vault read -field=disable_local_ca_jwt auth/homelab-k8s/config
vault read -field=token_reviewer_jwt_set auth/homelab-k8s/config
```

마지막 세 결과는 승인 API origin, true, false여야 한다. 역할은 각 파일의 SA·namespace·audience·policy·TTL과 일치해야 한다. 독립 격리 시험에서는 각 JWT로 로그인해 자기 data 읽기만 성공하고 상대 data 읽기, metadata 목록, 쓰기 및 타 SA 로그인이 거부되는지 확인한다. batch 토큰은 TTL로 만료된다.

## 3. 운영자 입력

쓰기 권한은 전용 공급자에게 별도로 부여한다. `python3 supply.py api --cas 0` 및 `python3 supply.py ghcr --cas 0`는 신뢰하는 로컬 터미널에서 값을 숨겨 입력받고 각각 한 경로에 JSON을 stdin으로 전달한다. 인수의 0은 첫 버전만 허용한다. 갱신 시 승인된 현재 KV version을 지정한다. 충돌 시 변경 이력을 확인한 뒤 다시 시도한다. 입력값과 목적지 Secret의 YAML을 로그·대화·Git·명령행에 기록하지 않는다.

- API 입력은 제한된 PostgreSQL 역할 `chit_api`의 비밀번호와 안정적인 환경별 서명 키다. 공급기는 비밀번호를 URI 구성요소로 인코딩해 `chit-db.internal:5432/chit`, `sslmode=verify-full`, `sslrootcert=/etc/chit/db/ca.crt`인 PostgreSQL URL을 구성한다. 앱은 해당 경로에 DB CA PEM을 읽기 전용으로 마운트해야 한다.
- 서명 키는 운영 비밀 저장소에서 CSPRNG로 **32바이트 이상을 최초 한 번 생성**해 base64로 인코딩한다. 공급기는 디코딩과 길이를 검사한다. 무작위 생성 여부는 발급자가 확인한다. DB 비밀번호만 갱신할 때 같은 서명 키를 다시 입력한다. 서명 키 교체는 기존 세션에 영향을 주므로 계획된 수동 변경으로 수행한다.
- GHCR 입력은 홈랩 전용 읽기 신원의 username 및 필요한 패키지만 읽는 token이다. VSO가 ghcr.io에 username과 base64(username:token)인 auth만 생성한다. 개인 계정 CLI 자격·이미지 발행 토큰은 사용하지 않는다. base64 값도 자격으로 보호한다.

## 4. 동기화와 회수

아래 server dry-run으로 설치된 CRD 및 admission을 확인한 후 적용한다. 기존 Secret은 자동 인수하지 않는다. 최초 생성이 끝나면 앱 담당자는 API Deployment에 두 환경 변수, kubelet에 `imagePullSecrets: [{name: chit-ghcr-pull}]`만 연결한다. 앱·worker·migrator에 sync SA를 지정하지 않는다. workload Pod의 `automountServiceAccountToken: false`는 앱 배포에서 설정한다. worker·migrator용 DB 권한/Secret은 별도 공급 계약이다. GHCR Secret을 컨테이너 환경이나 볼륨에 연결하지 않는다.

```sh
k apply --dry-run=server -k sync
k apply -k sync
k -n chit-prod get vaultstaticsecret
k -n chit-prod get secret chit-api-runtime chit-ghcr-pull \
  -o go-template='{{range .items}}{{.metadata.name}} {{.type}} {{range $k,$v := .data}}{{$k}} {{end}}{{"\n"}}{{end}}'
```

출력 타입·키가 계약과 일치해야 한다. 최초 동기화 이후 30초 주기로 데이터 HMAC을 비교한다. API 값 갱신 시 chit-api Pod 교체와 `/ready`를 확인한다. 동일 값 재공급과 GHCR 단독 갱신 시 API Pod template이 유지되어야 한다. API VaultStaticSecret spec 변경이나 목적지 drift 복구도 재동기화를 일으킬 수 있다. 실제 private digest pull, DB verify-full 및 readiness는 운영 앱에서 따로 관찰한다.

잘못된 값은 공급자가 이전 승인 값을 현재 CAS로 새 버전에 재공급한다. API 서명 키와 DB/GHCR의 발급 측 상태도 맞춰 복구한다. 전체 회수는 소비자를 먼저 중지하고 다음 순서를 따른다.

1. 두 VaultStaticSecret을 `k -n chit-prod delete vaultstaticsecret chit-api-sync chit-ghcr-sync`로 삭제한다. VSO 소유 목적지 Secret의 GC를 기다려 이름만 조회해 소멸을 확인한다. 기존 타 소유 Secret은 보존한다.
2. `k delete -k sync --ignore-not-found`로 전용 VaultAuth, Connection, SA와 binding/role을 회수한다. chit-prod와 앱 자체는 별도 소유다. 두 Vault role은 `vault delete auth/homelab-k8s/role/chit-api-sync`, `vault delete auth/homelab-k8s/role/chit-ghcr-sync`로 닫고 60초 잔여 TTL을 고려한다. 두 policy를 각각 `vault policy delete 이름`으로 회수한다. 독점 사용을 확인한 신규 auth mount만 `vault auth disable homelab-k8s`로 제거한다. KV mount 및 이력은 보존한다. 폐기·백업은 별도 승인 대상이다. 발급 측 실제 GHCR/DB 자격 회수는 해당 운영자가 수행한다.
3. 클러스터 전체에 다른 VSO 소비자가 있는지 확인한다. 전용 설치 전체 회수가 승인된 경우 `./operator.sh uninstall` 후 잔여 전용 namespace의 객체를 확인하고 비었을 때 `k delete namespace vault-secrets-operator-system`으로 정리한다. Helm이 보존한 공유 CRD는 유지한다. 복구 시 같은 chart, role/policy, SA와 sync를 위 순서로 재적용해 보존한 KV에서 재생성한다.
