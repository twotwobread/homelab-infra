# 단일 CPU 워커 외부 감시

독립 호스트에서 Python 3과 AWS CLI v2로 한 번씩 실행한다. 실행할 때마다 서울 리전과 STS 계정, 예약 소유자, EC2 유형·시각·프로필, [Karpenter 기본 태그](https://karpenter.sh/docs/concepts/nodeclasses/#spectags)와 실험 태그를 확인한다. 이 도구에는 클러스터 변경, Tailscale 기기 삭제, 볼륨·ENI·템플릿 삭제 기능이 없다.

## 사전 조건

- 한 번의 시험에만 쓸 `HomelabRun` 값을 UTC 기준 `cpu-YYYYMMDDTHHMMSSZ-8자리소문자hex`로 생성한다. 시작 시각은 **노드 풀을 열기 전**이다. EC2NodeClass에 이 태그와 `HomelabExperiment=karpenter-single-cpu`, `HomelabPool=homelab-cpu-poc`를 설정한다. 풀과 클래스는 모두 `homelab-cpu-poc`이며 클러스터는 `homelab`이다. 서울 t3.small 전용이다.
- 현행 45분 제한 초안에만 맞춘 도구다. 비용·실행 시간·외부 강제 종료 승인, 인증 수명, 독립 호스트의 시계와 절전 설정을 확인한다. 실제 종료 권한은 해당 실행의 태그 조건으로 제한한다. 조회 후 [종료 호출](https://docs.aws.amazon.com/cli/latest/reference/ec2/terminate-instances.html) 사이에 소유권이 달라질 위험은 CLI 검사만으로 사라지지 않는다.
- 제어면에서 추가 수요와 재생성을 차단할 담당자, 실행 ID·EC2 ID와 Tailscale device ID를 대조하고 기기를 강제 회수할 권한이 있는 담당자를 정한다. 준비되지 않으면 워커를 열지 않는다.

Karpenter 1.15.5의 사전 검증은 풀 라벨이 없는 임시 NodeClaim으로 시작 템플릿을 생성한다. 시작 템플릿 캐시 키에 태그가 포함되므로 검증용과 실제 템플릿이 각각 생성될 수 있다. 두 유형 모두 잔존 여부를 검사한다. IAM과 감시 도구에서 `karpenter.sh/nodepool` 값은 `homelab-cpu-poc` 또는 명시적인 빈 문자열만 허용한다. 누락과 다른 값은 거부한다. 두 경우 모두 별도 HomelabPool 값, 실행 태그, 클러스터 태그 두 개, 노드 클래스, 계정, 서울 리전, 유형, 역할 프로필, 실행 시각을 대조한다. 빈 값 허용은 실제 요청에도 적용되므로 시험 전에 단일 풀과 NodeClaim 감시를 확보하고 종료 전 재생성을 차단한다.

## 사용법

저장소 루트에서 `python3 -B -m unittest discover -s kubernetes/karpenter/guard`로 AWS를 호출하지 않는 테스트를 실행한다. 모두 OK여야 한다.

외부 타이머에는 같은 OS 사용자와 상태 디렉터리를 유지하고 매번 **같은** RUN을 전달한다. 실행 중 재생성하지 않는다. 다음 명령은 승인 후 독립 호스트의 저장소 루트에서 사용하는 예시다. 첫 줄은 읽기 전용이며 둘째 줄은 비상시 실제 종료를 허용한다. 두 모드를 동시에 실행하지 않는다.

```bash
python3 kubernetes/karpenter/guard/guard.py "${RUN:?}"
python3 kubernetes/karpenter/guard/guard.py "${RUN:?}" --confirm-reap "$RUN"
```

- 기본 기록 경로는 `~/.local/state/homelab-infra/cpu-guard`이다. `--state-dir`로 전용 0700 디렉터리를 지정할 수 있다. 관찰한 EC2·EBS·ENI ID를 보존한다. 기록 유실은 교체 감지 누락을 일으킨다.
- 독립 타이머로 30초 간격에 맞춰 호출하고 연속 실행 실패나 관찰 공백에 즉시 대응한다. 타이머가 0 이외의 반환값에도 재실행하는지 확인한다. 이 명령 자체는 예약하지 않는다. 시작 전 읽기 모드로 계정·권한·태그 충돌 여부와 타이머를 검증한다.
- 10분부터 `check-ready`가 나온다. NodeClaim 초기화, Node Ready와 Pod Running은 별도 확인한다. 미달이면 즉시 수요 차단 후 정상 회수한다. 35분부터 `drain`이므로 성공 여부와 무관하게 수요 제거, 풀 한도 0, 대상 NodeClaim 삭제를 진행한다.
- 40분 경과 또는 누적 인스턴스 2개 이상이면 `reap`이다. 명시적 확인 모드에서만 계정과 각 대상의 소유권을 다시 확인하고 종료 요청을 보낸다. 재생성 차단과 외부 타이머 가동은 병행한다. 시간과 동시 실행 수는 하드 한도가 아니다.
- 종료 코드 1은 실패, 2는 drain/reap 상태의 잔여 또는 미확인, 0은 그 외다. 0도 정리 완료를 뜻하지 않는다. `aws_clear`는 관찰한 모든 EC2에 대해 terminated와 연결 ID를 확인했고, 기록된 EBS·ENI 및 실행 태그로 검색한 EBS·ENI·시작 템플릿이 없을 때만 참이다. 조회에 잡히지 않은 자원이나 태그 누락을 배제할 수 없어 재조회와 독립 대조가 필요하다.
- EC2와 별도로 NodeClaim, Node, node-password Secret, Tailscale device ID 부재를 확인한 뒤 타이머를 해제한다. 외부 강제 종료는 Karpenter 정상 회수와 구분해 기록한다.
