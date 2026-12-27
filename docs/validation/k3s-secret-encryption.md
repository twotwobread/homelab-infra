# MiniPC K3s Secret 저장 암호화 — 2026-12-27 UTC

## 결과

`homelab`의 minipc 단일 서버(v1.36.5+k3s1)에 [K3s 기존 클러스터 활성화 절차](https://docs.k3s.io/cli/secrets-encrypt)를 적용했다. MiniPC의 Paseo 터미널에서 K3s 내장 kubectl `default` context를 사용했다. 노드 이름, `karpenter` Deployment, `argocd` Application으로 대상을 확인했다. 변경 범위는 `karpenter`만이 아니라 모든 namespace의 Secret이다.

- 최초: `Disabled, no configuration file found`. embedded etcd 디렉터리가 없고 실행 중인 k3s가 `server/db/state.db`를 열고 있었다. 실제 데이터스토어는 SQLite(Kine)다.
- 백업: 서버 토큰 파일 존재 및 권한 0600 확인. `/var/backups/k3s-secrets-20261227T1101Z/`(0700)에 기존 `config.yaml` 및 SQLite 온라인 백업 `state.db`(각 0600)를 생성했다. 백업 18,354,176바이트, `integrity_check` 통과. 같은 호스트의 복구용 사본이며 외부 복구·복원 훈련은 하지 않았다.
- `k3s secrets-encrypt enable` 후 `/etc/rancher/k3s/config.yaml.d/90-secrets-encryption.yaml`(0600)에 `secrets-encryption: true`를 추가했다. 기존 config.yaml은 수정하지 않았다. 이후 첫 재시작 직후 상태 조회가 노드 annotation 등록 전 일시 실패했다. 재시도하여 `Disabled / start / All hashes match`가 된 것을 확인했다.
- `k3s secrets-encrypt rotate-keys`에서 `reencryption finished` 확인 후 두 번째 재시작을 수행했다. **이미 활성화된 서버에서 이 초기화 절차를 반복하지 않는다.**
- 최종: `Enabled / reencrypt_finished / All hashes match`, AES-CBC, 암호화 설정 파일 0600. 읽기 전용 집계로 Kine의 이름별 최신 행 중 삭제되지 않은 Secret의 `k8s:enc:` 접두어 개수를 대조했다. 변경 전 0/12, 키 회전 직후 및 최종 재시작 후 12/12였다. 원문이나 키는 기록하지 않았다.
- K3s active, `/readyz` ok, minipc·homelab-pi Ready, Pod Running 13 / Succeeded 2, Argo CD karpenter Synced/Healthy, controller 0/0, NodeClaim 0. AWS 인증 및 rollout 검증은 별도다.

## 후속 접근 제한 (2026-12-27 11:12 UTC 이후)

- Notebook 관리자 디렉터리를 0755 → 0700, Vault 관리자 JSON을 0777 → 0600으로 제한했다. 소유자·단일 링크·일반 파일 여부와 변경 후 모드를 확인했다. 자격을 교체하거나 이전 노출 여부를 검증한 것은 아니다.
- MiniPC의 위 사전 백업 경로는 root:root 0700 → 0500, `state.db`, `config.yaml`, `state.db-shm`, `state.db-wal`은 모두 root:root 0600 → 0400으로 제한했다. WAL은 비어 있었고 읽기 전용 무결성 검사 통과, 일반 계정의 DB 읽기 거부를 확인했다. 복구할 때는 원본을 보존하고 보호된 별도 경로의 사본에서 작업한다.
- 접근 권한 강화는 백업 암호화가 아니다. 비관리자는 이전에도 읽을 수 없었으며 root는 여전히 접근 가능하다. K3s는 Enabled / reencrypt_finished, 최신 Secret 12/12 암호화, 과거 비암호화 행 12개, `/readyz` 정상. 백업을 삭제하거나 Kine 이력을 직접 수정하지 않았다.

## 남은 보호·복구 조건

최초 백업과 과거 리비전은 소급 보호되지 않는다. 직후 Kine의 이전 행에 암호화 접두어 없는 비어 있지 않은 Secret 값 12건이 남았다. SQLite 직접 수정이나 수동 제거는 하지 않았다. 정상 이력 정리 이후 재집계하고, 보호된 새 백업과 서버 토큰을 포함한 복구 가능성을 검증한 후 사전 백업의 보관 기한·안전한 폐기를 결정한다. 암호화 설정 파일이나 키를 지우거나 설정만 단순 해제하지 않는다. 현재 설정은 Secret API 접근 권한과 Pod의 파일 권한을 대체하지 않는다.
