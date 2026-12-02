# design-plan 사용 안내

기능 설계를 실행 가능한 작업 계획으로 정리하는 프로젝트 로컬 Agent Skill이다. 런타임 지침은 `SKILL.md` 한 파일이며, 이 안내는 사용·검토할 때만 읽는다. MCP, 실행 스크립트, 별도 모델 호출, 전역 설치는 필요 없다.

## 사용

Pi는 신뢰한 프로젝트의 `.agents/skills/`를 탐색한다. 이 변경이 포함된 브랜치/worktree에서 Pi를 시작하거나 `/reload`한 뒤 다음처럼 호출한다.

```text
/skill:design-plan 이 기능의 설계와 작업 계획을 작성해줘. 구현은 아직 하지 마.
/skill:design-plan 기존 계획의 중복을 줄이고 작업별 완료 기준을 명확히 해줘. 구현 파일은 변경하지 마.
```

스킬 이름을 지정할 필요는 없다. “이 기능 설계해줘”, “구현 계획 세워줘”, “기존 plan 정리해줘” 같은 요청에는 SKILL.md의 description과 저장소 `.harness/workflow.md`의 명시적 연결 지침에 따라 읽고 적용한다. 위 명령은 수동 호출 방법일 뿐 필수가 아니다. 단순 구현·상태 조회·승인된 계획 실행에는 계획 절차를 다시 시작하지 않는다. 이는 에이전트 행동 지침이며 런타임 hook으로 강제 실행하는 방식은 아니다. 다른 worktree에는 머지된 변경을 반영해야 하며, 실행 중인 기존 세션에 자동 배포되는 전역 스킬은 아니다. 재사용하려면 Agent Skills를 지원하는 환경에 같은 스킬 디렉터리를 제공하되, 전역·프로젝트의 동명 스킬 중복은 피한다.

저장소의 AGENTS와 하네스가 프로젝트별 제약·문서 위치·운영 승인을 정한다. 스킬은 이를 복제하거나 변경하지 않는다. 계획 작성과 구현은 별개 요청일 수 있고, 계획과 구현을 같은 PR에 담는 원칙은 설계 논의를 생략한다는 뜻이 아니다.

## 기대 동작 점검 사례

다음은 수동 평가 기준이며 모델 실행 테스트 결과가 아니다.

| 요청·상황 | 기대 동작 |
| --- | --- |
| 이미 명확한 작은 변경의 계획 | 짧은 목록, 불필요한 plan 파일·질문 없음 |
| 연결된 여러 컴포넌트의 기능 설계 | 한 계획 안에서 결정·작업·의존성·검증을 연결 |
| 모호한 인증 방식 | 구현을 바꾸는 질문·대안 논의 후 결정 반영 |
| 외부 API 지원 여부 미확인 | 선행 실험과 결과별 진행 조건, 성공 가정 금지 |
| 서로 독립적으로 출시 가능한 두 기능 | 별도 계획/PR 가능, 상위 내용 중복 금지 |
| 구현 중 국소적인 테스트 실패 | 같은 작업에서 수정·재검증, 하위 plan 생성 안 함 |
| 핵심 설계 전제 변경 | 영향받는 결정과 작업만 재논의·수정 |
| 운영 변경을 포함한 계획만 요청 | 대응을 설계에 반영하되 실제 운영 변경하지 않음 |

실제 효과는 후속 작업에서 계획 누락·재질문·문서 중복·소요 시간과 총 토큰을 비교한다. 짧은 지침만으로 절감률이나 모델의 지침 준수를 보장하지 않는다.

## 참고한 원칙

아래 도구의 아이디어를 참고해 이번 대화에서 합의한 절차로 작성했다. upstream 템플릿을 그대로 복제하거나 해당 도구의 설치·실행에 의존하지 않는다. 스킬 사용 시 이 자료들을 다시 읽을 필요는 없다.

- [Superpowers brainstorming](https://github.com/obra/superpowers/blob/main/skills/brainstorming/SKILL.md), [writing-plans](https://github.com/obra/superpowers/blob/main/skills/writing-plans/SKILL.md): 의도·접근 방식 합의 후 검증 가능한 작업으로 연결.
- [Ouroboros](https://github.com/Q00/ouroboros): 중요한 모호함 해소와 확인 가능한 인수 조건.
- [OpenSpec design template](https://github.com/Fission-AI/OpenSpec/blob/main/schemas/spec-driven/templates/design.md): 결정·근거·트레이드오프 구분, 설명 중복 방지.
- [Spec Kit plan template](https://github.com/github/spec-kit/blob/main/templates/plan-template.md): 프로젝트 제약과 계획의 일관성.

자동 하위 에이전트 실행, 작업별 계획 재작성, 필수 장문 문서와 반복 승인 절차는 채택하지 않았다.
