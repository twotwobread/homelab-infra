# Argo CD 초기 설치 검증

## 승인과 실행 범위

2026-12-02 사용자의 설치 승인에 따라 notebook WSL에서 지정 kubeconfig의 `homelab` context, `argocd` namespace에 Argo CD만 설치했다. Karpenter 설치/동기화, IAM 변경, EC2 생성, Vault/K3s 공개는 하지 않았다. minipc 호스트에 SSH 등으로 접속하지 않았다. kubeconfig와 시크릿 원문은 출력/복사/커밋하지 않았다.

설치 전 두 노드(`minipc`, `homelab-pi`)의 Kubernetes 버전 `v1.36.5+k3s1`을 확인했다. argocd namespace 및 Application CRD는 없었다.

## 설치 원본과 소유권

- `kubernetes/argocd/install/versions.json`: 공식 argo-helm chart `10.20.4`, Argo CD `v3.6.4`, chart SHA-256 고정.
- SHA-256: `e4bff97cb24481fdc6a55b5b9a9ce23df4e77b02e4d8319c3bd9c17d78038707`.
- `values.yaml`: minipc 배치, non-HA, 자원 요청/메모리 제한, ClusterIP, ingress 없음, local admin/anonymous 로그인 비활성, server TLS 활성. Dex/notifications 비활성.
- `install.sh`: 승인 표시 확인 → chart 다운로드/hash 검증 → 메모리 내 렌더 검사 → Helm server dry-run → atomic/wait 설치. 출력할 수 있는 dry-run manifest는 /dev/null로 버린다.
- `check-render.py`: 45개 렌더 객체에 대해 공개 Service/Ingress/hostPort/hostNetwork 부재, minipc 배치, credential payload 부재, Application 생성 부재 검사.

Argo CD 자체는 Helm release `argocd`가 소유한다. 버전/설치 절차는 Git으로 관리하되, 같은 release를 Argo CD self-management 대상으로 동시에 등록하지 않는다. Helmfile은 사용하지 않는다. chart/앱 버전은 고정했지만 모든 컨테이너 이미지를 digest로 고정한 구성은 아니다.

## 실제 결과

- Helm release: `deployed`, revision `1`, namespace `argocd`.
- Deployment: server/repo-server/redis/applicationset-controller 각각 Ready `1/1`.
- StatefulSet: application-controller Ready `1/1`.
- 주요 Pod 5개: minipc, Running, 재시작 0(설치 직후 조회 시점).
- redis-secret-init Job Pod: Completed. 이 Job은 클러스터 안에서 Redis 인증 정보를 생성한다. 해당 원문은 조회하지 않았다. 서버 TLS 인증서 등 런타임 Secret 역시 클러스터 내에서 관리되며 로컬로 추출하지 않았다.
- Service: 전부 ClusterIP, external IP 없음. Ingress 없음.
- Application/ApplicationSet: 없음.
- applications/applicationsets/appprojects CRD: NamesAccepted, Established.
- argocd-cm의 admin.enabled와 users.anonymous.enabled: 모두 false.
- 준비된 AppProject 1개와 Application 2개: Kubernetes server dry-run 통과. 실제 생성/동기화하지 않음.

이는 설치·readiness 검증이며 UI 로그인, Git/OCI repository 접근, 실제 GitOps sync 성공은 아직 검증하지 않았다. 서버가 사용하는 초기 TLS 인증서를 관리자 신뢰 체계에 연결하는 작업도 남아 있다. TLS 검증을 끄거나 인증서를 로컬로 추출하는 방식으로 우회하지 않는다.

## 재현과 운영 주의

저장소 루트, 지정 kubeconfig를 가진 승인된 notebook WSL에서만 실행한다. **운영 변경 명령이며 재실행도 변경 범위를 확인해야 한다.**

```bash
APPROVE_ARGOCD_INSTALL=homelab \
HELM_BIN=/absolute/path/to/helm \
bash kubernetes/argocd/install/install.sh
```

`HELM_BIN`은 Helm 3 실행 파일 경로다. `--atomic --wait --timeout 8m`은 실패 시 Helm rollback/uninstall을 시도하지만 CRD와 일부 hook 자원은 남을 수 있다. 실패/제거 시 namespace/CRD/Secret을 일괄 삭제하지 말고 실제 소유권과 잔존 자원을 먼저 확인한다. CRD는 keep=true이며 Application이 존재한 이후의 CRD 삭제는 관리 대상 전체에 영향을 준다.

## 다음 단계

1. 사설 UI URL/TLS 신뢰 경로와 기존 OIDC 연동을 설계하고 승인된 설정을 적용한다. 현재 admin/anonymous가 꺼져 있어 UI 로그인은 아직 불가하다. 초기 관리자 비밀번호를 출력하는 절차는 사용하지 않는다.
2. 공식 Karpenter OCI 저장소와 homelab-infra Git 접근을 등록·검증한다. private Git credential은 별도 안전 경로로 공급한다.
3. 작업 파일 리뷰/commit/push 후 Application의 placeholder revision을 승인 commit으로 교체한다.
4. controller IAM/auth와 bootstrap gate가 해결된 후 Karpenter 설치/동기화를 별도로 진행한다. 워커 한도 0과 테스트 Pod 분리는 유지한다. 유료 EC2는 새 비용/시간/정리 승인 없이는 생성하지 않는다.
