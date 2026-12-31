# site-verify-harness — Kaggle PLE ($400K) 대회 제출 저장소

**Google – Agent Harness on Physical-Engineering's Last Exam (PLE)**
마감 2027-01-06 08:59 KST · 제출물: Kaggle Writeup(≤2,000단어) + 이 저장소 1커밋(Apache-2.0)

하네스 한 줄 요약: **읽기전용 플래너(산출물 계약) → 엔지니어 워커 → 결정론적 Artifact Gate(0토큰) → 독립 Critic(숫자 재계산) → 수정 라운드 → Final 요약**.

| 파일 | 설명 |
|---|---|
| `PROJECT_PLAN.md` | 전체 계획(타임라인 D-6→D-0, Stage 1 전략, Actions 구조, 비용, 리스크) — **먼저 읽기** |
| `submission.yaml` | entry 이름·모델(`google-cloud/gemini-helium`)·install·serve·env |
| `serve.py` | WebSocket 진입점 (`taskbridge.run(harness.solve)`) |
| `harness.py` | 7단계 루프·예산·MCP 오프로드·압축 |
| `taskbridge.py` | 대회 샘플 프로토콜(Apache-2.0, 수정 없음) |
| `writeup_draft.md` | Stage 1 루브릭에 맞춘 영문 초안(자리표시자 포함) |
| `figures/` | `fig1_architecture.png/.svg` (그림 1) · 그림 2·3 생성 스크립트(`tools/make_figures.py`) |
| `.github/workflows/kit_check.yml` | GitHub Actions에서 `kit check`·`eval/run.py` 실행 |
| `tests/` | 목 평가자(WebSocket)·목 모델·목 MCP로 프로토콜 E2E + 단위 12개, 합계 14개 테스트 |
| `artifacts/` | **없음** — `eval/run.py` 실행 후 생성·커밋 |

## 로컬에서 지금 되는 검증

```bash
python -m pytest -q tests/                 # 14 passed (Docker·모델 불필요)
python tools/wordcount.py writeup_draft.md # 단어수 ≤ 2000
python tools/make_architecture.py           # 그림 1 재생성
python tools/make_figures.py --self-test    # 그림 2·3 스크립트 자가시험
# 대회 kit (Docker 불필요)
uv run python -m kit validate /path/to/this/repo   # -> ok: site-verify-harness, google-cloud/gemini-helium
```

## Docker 있는 곳(대표 PC 또는 GitHub Actions)에서

```bash
uv run python -m kit check ../kaggle-ple-2027 --cancel-test   # build·model·listen·smoke·mcp·cancel
uv run python eval/run.py ../kaggle-ple-2027                  # dev 29과제 → artifacts/
python -m kit artifacts ../kaggle-ple-2027
git add -A && git commit -m "harness + dev artifacts"
```
