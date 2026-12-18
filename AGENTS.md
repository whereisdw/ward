# ward — 담당 한 장 (기준: 전역 지침 1원칙 · 이력은 git · 긴 결정은 docs/ai/DECISIONS.md)

## 무엇
AI 코딩 에이전트(Claude Code·Codex)를 감싸 비밀값 유출·외부 연결·파괴 명령을 막는 Rust 명령줄 도구.
지금 손님 판: `ward audit` — 로컬 세션 기록을 읽기만 해서 이미 일어난 위험 행동 수를 센다(쓰기·네트워크·텔레메트리 0).
방향 원본: ~/Developer/lidawake/docs/plan/ward-master-plan-20261218.md (사장님 12-18). Lidnight 1.11.x 는 lidawake 담당.

## 숫자 (기계가 잼)
- 바깥 숫자 하나: 실제 사용자 = GitHub 릴리스의 `ward-*.tar.gz` 내려받기 수(설치 스크립트가 꼭 한 번 받음).
- 재는 명령: `scripts/number` → `{"asof","values":{"users":{"cur","prev"}}}`. GitHub 는 누적만 주므로 실행마다 ~/.local/state/ward/downloads.tsv 에 스냅샷을 쌓고 차이로 7일 창을 낸다. 못 재면 0 아닌 값으로 끝남.
- 손님 쪽 지문: `scripts/ship-fingerprint` → 최신 릴리스 태그 + 자산 목록 해시.

## 병목 (지금 하나)
첫 판 v0.1.0 을 냈지만 아무도 모른다. 다음: 이 도구가 정확히 맞는 사람(Claude Code·Codex 쓰는 개발자, Lidnight 구매자·체험자)에게 닿게 하기 → 내려받기 0→첫 1.
수요 증거(실제 사람 말 3건)는 GitHub Issue·별·내려받기로 모은다. 증거 전엔 막기(샌드박스) 코어를 크게 만들지 않는다.

## 내보내는 방법 (이것 하나)
1. 변경 → `cargo test --release` 통과 → 커밋(`gitleaks git --staged`).
2. Cargo.toml version 올리고 커밋 → `scripts/release` (시험·빌드·묶기·sha256·push·`gh release create`·지문 변화 확인까지 한 번에).
3. 손님 쪽 확인: `scripts/ship-fingerprint` 가 새 태그, `curl -fsSL https://github.com/whereisdw/ward/releases/latest/download/install.sh | sh` 가 새 판을 깐다.

## 지키는 것
- 출력에 비밀값을 절대 그대로 찍지 않는다(`[masked]`). 시험 픽스처의 가짜 키는 실행 중 조립한다(커밋에 키 모양 문자열 금지).
- 읽기 전용 약속: audit 는 쓰기·네트워크 0. 이걸 깨는 기능은 다른 명령으로.
- 미리 만든 판은 Apple Silicon 만(Homebrew rust 는 다른 대상 없음). 다른 기기는 `cargo install --git`.
- 공용 Homebrew tap(whereisdw/homebrew-tap)은 Lidnight 것이라 손대지 않는다.
