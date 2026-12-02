# 서울 EC2 워커의 부트스트랩 시크릿 읽기 검증

**2026-12-02 결과:** Tailscale 가입 전, 기존 `homelab-k3s-worker-bootstrap` 인스턴스 프로파일의 EC2에서 서울 리전의 OAuth 클라이언트와 K3s 워커 토큰을 모두 읽었다. 역할의 `GetSecretValue` 권한과 두 `AWSCURRENT` 응답을 검증한 것이며, 자격 증명의 유효성이나 K3s 가입을 검증한 것은 아니다. 테스트 EC2와 루트 EBS는 정리했다. 적용한 IAM 정책은 유지 중이다.

## 무엇을 확인했는가

| 단계 (UTC) | 결과 | 근거와 한계 |
| --- | --- | --- |
| IAM 적용 | 기존 인라인 정책 교체 | 기존 이름 `read-tailscale-bootstrap-key`를 유지하고 예전 `tailscale-auth-key` 허용을 제거했다. `DescribeSecret`으로 확인한 실제 ARN 두 개만 허용하며, 적용 후 정책을 재조회해 파일과 일치함을 확인했다. |
| 정책 시뮬레이션 | 서울 요청 허용 | 요청 context 없이 실행하면 두 ARN 모두 `explicitDeny`, `AllowedByOrganizations:false`. 서울 요청 리전과 HTTPS를 명시하면 둘 다 `allowed`. K3s 토큰에서 리전만 지정해도 허용, HTTPS만 지정하면 거부였다. 특정 SCP 본문은 확인하지 않았다. |
| 첫 EC2, 06:10 | 판정 불가 | `i-07ddb71a73d0143a2`는 성공·실패와 무관하게 종료하는 트랩 때문에 자체 종료됐다. 콘솔이 비어 있어 읽기 결과는 알 수 없다. 종료 후 실행 태그 EBS 및 연결 ENI가 없음을 확인했다. |
| 두 번째 EC2, 07:45 | 실제 읽기 성공 | 즉시 종료 트랩을 제거하고 직렬 콘솔로 결과를 보냈다. 초기 조회는 비어 있었지만 실행 중 재조회하여 아래 네 표시를 확보했다. 당시 CloudTrail 조회에는 관련 읽기 기록이 아직 보이지 않아 성공 근거는 콘솔로 한정한다. |
| 정리, 07:55 | EC2 종료·EBS 삭제 확인 | 계정·실행 태그·인스턴스·볼륨을 대조해 `i-0b444729750606f2e`만 종료했다. waiter 이후 `terminated`, 루트 볼륨 `vol-0eff9643ccd91e42e` 직접 조회에서 `InvalidVolume.NotFound`, 외부 타이머 `inactive` 확인. 실제 청구액은 미확인. |

```text
WORKER_READ_TEST role_identity_pass
WORKER_READ_TEST tailscale-oauth-client read_pass
WORKER_READ_TEST k3s-agent-token read_pass
WORKER_READ_TEST exit=0
```

`role_identity_pass`는 STS 계정과 assumed-role 이름이 예상값과 일치한다는 뜻이다. `read_pass`는 해당 `GetSecretValue` 호출이 성공했고 응답에 `AWSCURRENT`가 있다는 뜻이다. AWS CLI 출력은 메타데이터로 제한했다. 콘솔 전체나 원문 응답을 결과 파일로 보존하지 않는다.

## 재사용할 파일과 순서

아래 절차는 저장소 루트 기준이다. **PR 머지는 운영 정책 적용이나 유료 테스트 실행이 아니다.** 재실행 전에 계정·리전·예산·종료 책임을 다시 확인한다. 이 실험의 승인 범위는 한 번에 1대·최대 60분·US$2였고 새 NAT Gateway나 유료 VPC endpoint는 만들지 않았다.

1. **IAM 변경 검토:** [현재 정책](../../auth/aws/worker-bootstrap-read-policy.json)과 [변경 직전 스냅샷](../../auth/aws/worker-bootstrap-read-policy.previous.json)을 비교한다. 대상은 계정 `579138739082`, 리전 `ap-northeast-2`, 역할 `homelab-k3s-worker-bootstrap`의 인라인 정책 `read-tailscale-bootstrap-key`다. 실제 두 ARN에만 `GetSecretValue`를 허용한다. 시크릿을 삭제 후 재생성하면 ARN을 다시 확인한다. 롤백 시에도 운영 정책이 이번에 적용한 버전과 일치하고 다른 변경이 없는지 먼저 확인한다. 승인 후 `aws iam put-role-policy`의 `--role-name`과 `--policy-name`에 위 이름, `--policy-document`에 해당 JSON의 `file://` 경로를 사용하고 재조회한다. 롤백은 실제 실행하지 않았다.
2. **읽기 전용 사전 평가:** notebook WSL의 승인된 관리 세션에서 `bash auth/aws/check-worker-bootstrap-access.sh`를 실행한다. 실제 ARN별로 평가하며 `aws:RequestedRegion=ap-northeast-2`, `aws:SecureTransport=true`에서 모두 허용되면 종료 코드 0이다. CLI 리전이나 ARN의 리전은 평가용 context를 대신하지 않는다. SCP의 누락 context는 [시뮬레이터 결과에 나타나지 않을 수 있다](https://docs.aws.amazon.com/IAM/latest/UserGuide/access_policies_testing-policies.html).
3. **실제 읽기:** [테스트 user data](../../auth/aws/test-worker-secret-read.user-data.sh)는 일회용 EC2 전용이다. 기존 노드에서 직접 실행하지 않는다. 재검증은 Amazon Linux 2023 x86_64, `t3.micro` standard credits, 기존 인터넷 경로와 프로파일, IMDSv2 필수(hop limit 1), 암호화 gp3 8 GiB 및 `DeleteOnTermination=true`로 수행했다. 인스턴스 자체 shutdown 동작을 **terminate**로 지정해야 내부 50분 타이머가 정지 대신 종료한다.
4. **관측·안전장치:** 실행마다 고유 `WorkerReadTest=worker-read-YYYYMMDDTHHMMSSZ` 태그를 지정하고 launch 전에 notebook 측 독립 종료 타이머를 준비한다. 두 번째 실험에서는 54분 후 [태그 기반 종료 스크립트](../../auth/aws/terminate-worker-read-test.sh)를 실행하도록 예약했다. notebook 실행 상태와 관리 세션 유효성에 의존하므로 내부 타이머도 유지한다. 인스턴스가 실행 중일 때 `GetConsoleOutput`의 `--latest` 결과에서 위 표시만 확인한다. 출력이 비어 있거나 종료 코드가 없으면 성공으로 판정하지 않는다.
5. **회수:** 대상 실행 ID·인스턴스·볼륨을 확인한 뒤 notebook에서 `bash auth/aws/terminate-worker-read-test.sh "$RUN_ID"`로 해당 실행을 종료할 수 있다. 종료 요청 성공만으로 정리 완료가 아니다. `instance-terminated` waiter와 실제 상태, 기록한 볼륨 ID의 삭제를 확인한 뒤 외부 타이머를 중지한다.

## 후속 검증

- 무관한 **실존하는 비민감 대상**에 대한 실제 `AccessDenied`는 아직 검증하지 않았다. 과거 `tailscale-auth-key`는 존재하지 않아 부정 테스트 대상으로 쓰지 않았다.
- Karpenter 설치, `EC2NodeClass` 프로파일 연결, 일회용 Tailscale 가입키 발급, 전용 워커 토큰 기반 K3s 가입, NodeClaim 초기화와 동시 증설·회수는 별도 작업이다. 기존 Tailscale PoC 머신 삭제는 이번 EC2의 가입·회수 증거가 아니다.
- 라이브 가입 전 노출된 OAuth credential 교체를 권고한다. 서버 토큰은 사용하지 않는다. [발행 절차](../security/worker-bootstrap-secret-publish.md)는 워커 읽기 테스트와 분리한다.
