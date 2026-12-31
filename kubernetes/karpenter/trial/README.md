# 단일 CPU 시험용 렌더링

[워커 템플릿](../workers/)과 [시험 Pod](../tests/pod.yaml)를 읽어 실행별 JSON을 생성한다. Kubernetes와 AWS에는 접속하지 않는다. 검토한 YAML의 SHA-256이 바뀌면 입력 변경의 안전성을 확인하고 렌더러의 REVIEWED 값을 갱신한다.

## 입력과 산출물

이 디렉터리에서 Python 3과 PyYAML을 사용한다. AMI는 승인된 Ubuntu amd64 워커 이미지, SUBNET과 SG는 검토한 서울 서브넷 및 보안 그룹이다. RUN은 [외부 감시기](../guard/README.md)와 IAM 정책에 사용한 동일한 cpu-YYYYMMDDTHHMMSSZ-8자리소문자hex 값이다. OUT은 저장소 밖 보호된 경로 아래에 새로 만들 절대 경로다.

```sh
python3 -B render.py --ami "$AMI" --subnet "$SUBNET" --sg "$SG" --run "$RUN" --out "$OUT"
```

-B로 바이트코드 파일을 생략한다. 성공하면 0700 디렉터리 안에 권한 0600의 파일 3개가 생긴다. 기존 디렉터리는 재사용하지 않는다. 중간 실패한 결과를 적용하지 않는다.

- nodeclass.json은 /dev/sda1 암호화 8 GiB gp3 단일 볼륨과 IMDSv2 필수, hop limit 1을 지정한다. 실제 RootDeviceName과 AMI의 추가 볼륨 유무는 실행 전에 별도 확인한다.
- nodepool.json은 CPU·메모리 한도와 자발적 회수 예산을 0으로 둔다. 승인한 실행 절차에서만 한도를 별도로 연다. 정상 회수 검증은 해당 NodeClaim 삭제가 필요하다.
- pod.json은 karpenter-poc의 cpu-smoke다. 해당 실행 ID가 있는 풀만 선택한다. [Docker Official Images의 BusyBox 1.37 Linux amd64 매니페스트](https://github.com/docker-library/repo-info/blob/master/repos/busybox/remote/1.37.md#busybox137---linux-amd64) digest를 고정한다. 이미지 pull, applet 실행 및 네트워크는 실환경에서 별도 검증한다.

## 재시험용 첫 부팅 수정

기본 명령은 AMI에 포함된 가입 도구를 유지한다. 승인된 기존 이미지의 umask 수정 재시험에서만 렌더 명령에 `--refresh-bootstrap`을 추가한다. 기존 7329ee5의 bootstrap.py와 검토된 수정본 각각의 SHA-256을 렌더러에 고정했다. 새 파일의 해시가 일치할 때만 gzip과 base64로 인코딩한 소스를 userData에 포함한다. 추가 다운로드는 없다.

첫 부팅 시 기존 /usr/local/libexec/homelab-worker.py가 일반 파일이고 기존 해시와 일치해야 한다. 같은 디렉터리에서 복원한 수정본의 해시를 다시 검사하고 root:root, 0755로 설정하여 원자적으로 교체한다. 이후 기존 homelab-worker-bootstrap을 실행한다. 해시 검사가 실패하면 가입을 중단한다. AMI 원본은 바뀌지 않는다.

운영 시험에서는 먼저 nodepool.json의 한도와 회수 예산이 0임을 확인하고 해당 NodePool을 생성한다. 다음으로 nodeclass.json의 EC2NodeClass를 생성한 뒤 준비 상태와 외부 감시기를 확인한다. 승인된 시점에만 한도를 열고 Pod를 생성한다. 디렉터리 전체를 일괄 적용하지 않는다.

## 검증

같은 디렉터리에서 `python3 -B -m unittest -v`를 실행하면 오프라인 검사 8개가 통과해야 한다. 실제 시험에서 컨텍스트 homelab과 네임스페이스 karpenter-poc를 확인하고, Pod가 Ready가 된 뒤 다음을 별도로 검증한다.

1. cpu-smoke에서 nslookup으로 kubernetes.default.svc.cluster.local을 조회한다.
2. 기존 노드의 승인된 진단 Pod에서 워커 Pod IP의 TCP 8080 경로 /를 조회한다. 결과 본문이 이번 RUN과 일치해야 한다.
3. cpu-smoke에서 wget으로 기존 노드의 진단 Pod IP와 포트를 직접 호출해 상대방의 예상 본문을 확인한다. 프록시나 Service 경유 응답으로 양방향 Pod 통신을 판정하지 않는다.

기존 노드에 HTTP 응답을 제공할 대상이 없다면 별도로 준비해야 한다. 이 렌더러는 상대 Pod나 외부 노출용 Service를 만들지 않는다.
