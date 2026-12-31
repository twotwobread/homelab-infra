# CPU 서비스 워커 설계

`serving`은 미적용 설계다. 실험용 IAM은 이 풀의 생성·회수에 사용할 수 없다. 이 설계에서는 워커의 기존 가입용 인스턴스 프로필을 참조하며, 운영 전 컨트롤러 권한과 워커 권한을 따로 검토해야 한다.

이 디렉터리에서 실행한다. AMI, SUBNET, SG에는 서울에서 검토한 가입용 이미지와 네트워크 ID를 사용한다. OUT은 기존 보호 디렉터리 아래에 새로 만들 절대 경로다.

```sh
python3 -B render.py --profile serving --ami "$AMI" --subnet "$SUBNET" --sg "$SG" --out "$OUT"
```

`--run`은 허용하지 않는다. API를 호출하지 않고 `nodeclass.json`, `nodepool.json`만 생성한다. 이름은 모두 `homelab-cpu-serving`이다. 서울 온디맨드 t3.small로 한정하고 CPU와 메모리 한도는 모두 0으로 둔다. 빈 노드는 60초 후부터 한 번에 한 대씩 자발적 회수 대상이 된다. 서비스 풀 활성화에는 별도 IAM 설계와 비용 승인, 영속 이미지, 모니터링과 복구 검증이 필요하다.

## 서비스 Deployment 예시

애플리케이션의 `spec.template.spec`에 넣을 예시다. 서비스 워커의 테인트를 허용하고 집 노드를 선호한다. 홈 노드에 아래 예시 라벨을 미리 지정해야 하며 이 렌더러는 기존 노드를 변경하지 않는다.

```yaml
tolerations:
  - key: homelab.local/workload
    operator: Equal
    value: cpu-serving
    effect: NoSchedule
affinity:
  nodeAffinity:
    preferredDuringSchedulingIgnoredDuringExecution:
      - weight: 100
        preference:
          matchExpressions:
            - key: homelab.local/location
              operator: In
              values: [home]
```

선호도는 배치를 보장하지 않는다. 기존 노드가 충분해도 Karpenter가 선호도를 고려해 새 노드를 검토할 수 있다. 두 아키텍처를 모두 지원하는 이미지인지 확인하고, amd64만 지원한다면 별도 아키텍처 조건을 둔다. 실험용 강제 파드 분산 규칙이나 실험 라벨은 서비스에 그대로 적용하지 않는다.
