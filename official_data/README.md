# Kaggle PLE 공식 데이터·스타터킷 접근 목록 (읽기 전용 조사, 2026-12-31 08:2x KST)

확인 방법: Kaggle 대회 페이지를 **로그인 없이** 열람(원격 브라우저는 Kaggle 로그아웃 상태였음).
실제 다운로드는 하지 않았고, "무엇을 어디서 받는지"만 기록한다.

## 1. Kaggle 대회 페이지 상태

- URL: https://www.kaggle.com/competitions/physical-engineerings-last-exam
- 유형: **Featured Hackathon** · 상금 $400,000 (1등 $250,000 / 2등 $100,000 / 3등 $50,000)
- 탭: `Overview` · `Writeups` · `Code` · `Discussion` · `Rules` — **`Data` 탭 없음**
  - `/data` 로 직접 들어가면 "We can't find that page." (Kaggle이 데이터를 호스팅하지 않음)
- 상단 버튼 문구: **`Join Hackathon`** (로그아웃 상태라 누르지 않음. 로그인 후 규칙 동의 창이 뜨는 구조)
- 마감: 2027-01-05 23:59 UTC = **2027-01-06 08:59 KST** ("6 days to go")
- 현재 공개 수치: 12,923 Entrants / 689 Participants / 656 Teams / 656 Submissions
- `Code` 탭: 공개 노트북(커뮤니티 harness들) 목록은 로그인 없이 보임. 예: "PLE harness audit daily"(14표), "PLE-Bench: Context Engineering for Agent Harnesses"(30표), "PLE Agent Harness Baseline: Dev Mean Reward 0.491" 등
- `Rules` 탭: 로그인 없이 전문 열람 가능(팀 최대 5인, 팀당 제출 1개, 제출물 오픈소스 라이선스 Apache-2.0/MIT + Writeup CC BY 4.0, 18세 이상, 제재국 거주자 불가 등)

## 2. 데이터(Dev 29문제) — Hugging Face gated

- https://huggingface.co/datasets/google/physical-engineerings-last-exam
- **gated 데이터셋**: HF 데이터셋 페이지에서 약관 동의 → Hugging Face read 토큰 발급 → `export HF_TOKEN=...`
- Kaggle Data 탭으로는 받을 수 없음.

## 3. 스타터킷 — 공개 GitHub 저장소

- https://github.com/google-research/ple (Apache-2.0)
  - `kit/` — `python -m kit check` / `kit artifacts` (check.py, artifacts.py, build.py, compose/, model_proxy/, protocol.py, relay.py, spec.py, stack.py, capture.py, export.py, harbor_*.py, README.md)
  - `eval/` — `run.py`, `dev_set.yaml`, `README.md`
  - `sample_submissions/` — `minimal/`, `plan-verify/`, `node-protocol/`, `custom-openai/`, `local-model/`, `hermes-opus/`, `pi-opus/`, `agy-gemini/`, `taskbridge.py`, `README.md` (스타터 8종)
  - `docs/` — `artifacts.md`, `local-models.md`, `models.md`, `protocol.md`, `rules.md`
  - 루트: `README.md`, `pyproject.toml`, `LICENSE`, `CODE_OF_CONDUCT.md`, `CONTRIBUTING.md`
- 실행 요건(README 기준): Docker + uv, `uv tool install harbor==0.20.0 --with websockets`, 샘플 복사 `cp -r sample_submissions/pi-opus ../my-harness` 후 `uv run python -m kit check ../my-harness`, `uv run python eval/run.py ../my-harness`
- 로컬 실행용 모델 프록시: `gcloud auth application-default login` + `VERTEXAI_PROJECT`, `kit/model_proxy/start.sh` (google-cloud 모델의 로컬 실행은 GCP 과금 필요; Stage 2 평가는 Google이 키 제공)
- 스폰서 모델 14종 표는 대회 Overview에 공개(예: google-cloud/gemini-4-carbon, claude-opus-5-6 등). README에는 12종으로 적혀 있음(업데이트 지연).

## 4. 참고: 제출 구조 (Overview)

- Stage 1: Kaggle Writeup(2,000단어 이내) + GitHub repo URL·40자리 commit SHA, 3개 필수 그림(아키텍처, score-vs-cost, dev 29문제 실패 분석). 상위 100팀 → Stage 2
- Stage 2: 숨은 56문제 × 3회 실행, 성능·비용 Pareto 상위 3팀 시상 (최소 평균 0.138)
- 제출은 대회 `Writeups` 탭 → New Writeup → Project Links에 GitHub repo 링크 + 상단에 commit SHA. (ple-bench.com 직접 등록은 종료)
