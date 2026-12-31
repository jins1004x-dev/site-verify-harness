# Kaggle PLE 트랙 — 프로젝트 계획서 (D-6 → D-0)

> 대상 대회: **Google – Agent Harness on Physical-Engineering's Last Exam (PLE)**
> 마감: **2027-01-05 23:59 UTC = 2027-01-06(수) 08:59 KST** · 상금 $400,000 (1위 $250K / 2위 $100K / 3위 $50K)
> 작성: 2026-12-31 08:xx KST · 상태: **1차 골격 완성(로컬 검증 완료), dev 실행 전**

---

## 0. 지금 있는 것 (한눈에)

| 파일 | 상태 | 검증 |
|---|---|---|
| `submission.yaml` | 완성 (entry `site-verify-harness`, `google-cloud/gemini-helium`) | `kit validate` 통과: `ok: site-verify-harness, google-cloud/gemini-helium (Gemini Helium); egress none` |
| `serve.py` | 완성 — WebSocket 진입점, `taskbridge.run(harness.solve)` | 아래 테스트로 확인 |
| `harness.py` | 완성 — 7단계 루프(Recon→Plan→Work→Gate→Critic→Fix×2→Final), 시간·토큰 예산, MCP 카탈로그 오프로드, 컨텍스트 압축, zip 게이트·요구 파일명 검사·도메인 힌트 | 단위 12 + 프로토콜 E2E 2 = **14 tests passed** |
| `taskbridge.py` | 대회 샘플 그대로 (Apache-2.0, 1,528줄) | — |
| `LICENSE` | Apache-2.0 | 제출 요건 |
| `.github/workflows/kit_check.yml` | 완성 — Docker 없는 로컬 환경 대신 GitHub Actions에서 `kit check` | YAML 파싱 확인 |
| `writeup_draft.md` | 1차 초안 (영문, 1,233단어 / 2,000 한도, 자리표시자 73개) | `tools/wordcount.py` |
| `figures/fig1_architecture.png/.svg` | 완성 (그림 1: 아키텍처) | `tools/make_architecture.py` |
| `tools/make_figures.py` | 완성 — `runs/*/results.json`에서 그림 2(점수-비용)·그림 3(실패 분해) 생성 | `--self-test` 통과 |
| `tests/` | 목 평가자(WebSocket)·목 모델(OpenAI 호환)·목 MCP 앱으로 실제 프로토콜 E2E | `pytest -q tests/` → 14 passed |
| `artifacts/` | **없음** — Docker + 모델 키로 `eval/run.py`를 돌려야 생성됨 (임의 생성 금지) | 미실행 |

> ⚠️ **아직 없는 것**: `artifacts/` (dev 29과제 결과). 이 폴더는 반드시 `uv run python eval/run.py`가 만든 것이어야
> 하며 손으로 만들면 안 됩니다. 이 작업환경에는 Docker·HF 데이터셋 접근·모델 키가 없어 만들 수 없었습니다.

---

## 1. 공식 문서에서 확인한 사실 (출처)

| 항목 | 확인 내용 |
|---|---|
| 규모 | 85과제(구조 10·토목 18·전기 27·기계 30), 공개 dev 29 + 은닉 테스트 56(구조 6·토목 9·전기 18·기계 23) |
| 제출물 | Kaggle Writeup 1편(**2,000단어 이내**) + GitHub 공개 저장소 1커밋: `submission.yaml`, `serve.py`/`harness.py`, `LICENSE`(Apache-2.0 또는 MIT), 압축 안 한 `artifacts/` |
| Writeup 필수 | 루브릭 5항목 + **그림 3개**: ①아키텍처 ②score-vs-cost ③dev 실패 분해 + 커버 이미지. 상단에 repo URL + 40자 커밋 SHA. `Project Links`에 repo 링크 |
| Stage 1→2 | 상위 100팀이 Stage 2(은닉 56과제) 진출. **Stage 2 최종 후보는 평균 0.138 이상** 필수. Stage 1은 자격 게이트이고 Stage 2 점수로 1~3위 결정(동점 시 Stage 1 점수)→ **Writeup 은 통과 문턱, 순위는 Stage 2 점수·비용 Pareto** |
| Stage 2 실행 | 과제당 새 컨테이너, 6시간, **총 100M 토큰 상한(입력+출력, 캐시 재읽기 포함)**, 3회 반복 실행 평균. serve 컨테이너 2 CPU/4GB/512 프로세스 |
| 모델 | Google 후원 **14종** (`google-cloud/<id>`): Gemini 4 Argon/Carbon/Neon/Hydrogen/Helium, Gemini 3.8 Flash, Gemini 3.1 Pro preview, Claude Opus 5.6/5.5, Claude Sonnet 5.6, GPT-OSS 120B, GLM 5.2, Gemma 4 26B, Llama 4 Maverick. 12/30 추가된 Helium·Opus 5.6·Sonnet 5.6 포함 |
| 잠정 가격(1M 토큰, 1/1M) | Helium $1.50/$7.50/$0.075 · 4-Hydrogen $1.50/$7.50 · 3.8 Flash $1.50/$7.50 · Sonnet 5.6 $2/$10/$0.10 · Opus 5.5·5.6 $4/$20/$0.20 · GLM 5.2 $1.40/$4.40 · GPT-OSS $0.09/$0.36 · Llama4 Maverick $0.35/$1.15 · Gemma4 $0.15/$0.60 |
| dev 실행 | **무료 크레딧·VM 없음.** 로컬 오픈웨이트(Ollama/vLLM 등)나 **본인 API 키**(학습·데이터 공유 OFF)로 dev 산출물 생성 가능 → 마지막에 `model_api`를 후원 모델로 바꿔 커밋해도 실격 아님(Writeup에 생성 모델·judge 기재) |
| 로컬 검증 | `uv run python -m kit check` (Docker 필요) 단계: submission.yaml → files → build → model → listen → smoke → mcp → cancel → artifacts. `kit validate`·`kit artifacts`는 Docker 불필요 |
| 제출 규칙 | 마감까지 un-submit/수정/재제출 가능. 비공개 repo는 `ple-submission` GitHub App 설치 후 마감 직후 공개 전환 |
| 조직위 FAQ(12/21, 12/30) | 개발 인프라 무료 제공 없음 / 부분 dev 산출물 허용(과제 누락은 경고·0점, **가짜 산출물 금지**) / 서버 경유 외부 LLM 금지 / 제공자 호스팅 도구(웹검색 등) 금지 |

출처: Kaggle 대회 Overview·Timeline·Rules, `github.com/google-research/ple`(README·docs/models.md·docs/protocol.md·docs/artifacts.md·kit/README.md·eval/README.md·eval/dev_set.yaml), `ple-bench.com/competition/guide`, `ple-bench.com/competition/agents`, 토론글 771070(FAQ)·761530(가격표).

**미확인**
- 이 작업환경에 Docker가 없어 `kit check`·`eval/run.py` 실제 실행은 미검증 (프로토콜은 목 평가자로 E2E 검증).
- 개인 API 키로 `kit check`(local-only entry)를 돌릴 때의 정확한 실패/통과 문구 — FAQ는 "local-only entry는 ready to submit을 보고하지 않음"이라고만 안내.
- organizer가 dev 산출물을 "본인 키 모델"로 만들 때의 judge 설정 세부 비용.
- `submission.yaml`의 `google-cloud/gemini-helium`은 현재 kit에 있음(검증됨). `claude-sonnet-5-6`·`claude-opus-5-6`은 "kit 업데이트 예정"이라 지금은 validate 실패 가능.

---

## 2. 왜 이 하네스인가 (설계 요지)

1. **결정론적 Artifact Gate (0토큰)** — 제출물 경로·존재·비어있지 않음·형식 파싱(docx/xlsx/json/csv/py/pdf/ifc)을 모델 호출 없이 과제 컨테이너 안에서 검사. 더해 플래너 계약의 `must_include` 항목이 산출물 텍스트에 실제로 들어있는지 **계약 커버리지**까지 검사한다(0건이면 `COVERAGE` 경고). "아무것도 없어서 0점"을 LLM 비용 없이 막는다.
2. **플래너의 산출물 계약(contract)** — 읽기 전용 플래너가 지시문 + 파일을 읽고 `{path, format, must_include, checks, codes, risks, steps}` JSON을 만든다. 이후 모든 단계가 이 계약을 프롬프트에 넣어 하위 질문 누락을 막는다.
3. **독립 Critic(새 컨텍스트)** — 워커의 대화를 물려받지 않고 파일을 다시 열어 **숫자를 코드로 재계산**하고, 알려진 실패 유형(도면 주기 오독, 코드 조항/판 오선택, 단위 오류, 조기 종료, 자리표시자, 표-서술 불일치)을 훑어 JSON gap 목록을 돌려준다. 워커가 gap만 고치는 루프 최대 2회.
4. **MCP 카탈로그 오프로드** — 앱 도구 목록이 500KB를 넘을 수 있어 컨텍스트에 넣지 않고 `mcp_search`(키워드 점수 top-12, 인자 목록 포함) + `mcp_call`(JSON 인자) 두 도구만 노출.
5. **이중 예산** — 시간 비율(plan 6%·work 55%·critic 68%·fix 80%→95%·마감 90초 전 final)로 `done` 프레임을 보장. 토큰은 **입력+출력(캐시 포함)** 으로 85M 소프트 캡(100M 상한 - 예비 1.5M), 130k 토큰 추정 초과 시 오래된 도구 출력 축약 → 오래된 단계 통째 삭제(assistant tool_call과 tool 결과는 절대 분리 안 함).
6. **모델 중립** — OpenAI Chat Completions 경로 하나로 14개 모델 대응, 패밀리별 추론 강도 기본값(claude/glm `max`, gemini 4 neon/hydrogen/helium `xhigh`, 그 외 `high`), Claude는 캐시 마커.
7. **Final summary 호출(도구 없음)** — rubric judge가 `done.final_message`를 읽으므로 220단어 이내 요약(경로·핵심 수치·가정)·`session.final_message`가 비면 게이트 결과로 자동 요약.

**Stage 2 target model = `google-cloud/gemini-helium`** ($1.50/$7.50, 1M 컨텍스트, xhigh). 이유: 지금 kit에서 validate 통과하고, 성능-비용 Pareto에서 Opus 5.5/5.6의 1/2~1/3 가격. 대안 비교용으로 `claude-opus-5-5`, `gpt-oss-120b`(최저가)를 교차모델 표에 쓴다.

---

## 3. 타임라인 (D-6 → D-0)

| 날짜(KST) | 할 일 | 담당 |
|---|---|---|
| **D-6 · 12/31(목) 오전** | ✅ 골격 완성·로컬 테스트 10건 통과·kit validate 통과 | AI팀(완료) |
| **D-6 · 12/31(목) 09:3x** | ✅ HF dev 29과제 메타데이터 비공개 분석(`private_analysis/`, gitignore) → zip 게이트·파일명 검사·도메인 힌트·시간 배분 반영, 14 tests passed, Actions `validate-and-tests` success (commit b029a1b) | AI팀(완료) |
| **D-6 · 12/31** | ① Kaggle 가입·대회 Join·규칙 동의 ② GitHub 저장소 생성 + 이 폴더 push (비공개면 `ple-submission` 앱 설치) ③ Hugging Face 데이터셋 약관 동의 + read 토큰 발급 ④ 개인 모델 키(예: Gemini API) 준비 → Actions secrets 등록 | **대표님** (계정·인증) |
| **D-6 · 12/31 저녁** | Actions `kit-check-local-model` 수동 실행(`local_model_api: gemini/<모델>`) → build/listen/smoke/mcp/cancel 통과 확인. 실패 로그로 하네스 수정 | AI팀(로컬) + CI |
| **D-5 · 1/1** | `dev-set-personal-model`로 **비-MCP `checks` 5과제** 먼저 실행(`data-hall-mep-routing`, `wind-diaphragm-shear`, `roof-deck-design`, `seismic-diaphragm-shear`, `mv-conveyance-study` 등) → 실제 평가자 적합성 확인, 게이트/크리틱 동작 점검 | CI + AI팀 |
| **D-4 · 1/2** | 29과제 전체 dev 실행(1차, `TOKEN_BUDGET` 낮춤·`REASONING_EFFORT` 조정). 실패 유형 라벨링 → `figures/failure_labels.json` | CI + AI팀 |
| **D-3 · 1/3** | 어블레이션(A 기준선 → +게이트 → +크리틱). 비용 낮은 모델로 부분집합 실행. 하네스 튜닝(프롬프트·fix 라운드 수) | CI + AI팀 |
| **D-2 · 1/4** | 2번째 모델 교차 실행(교차모델 표). `artifacts/` 최종 확정(마지막 하네스 변경 후 **재실행**). 그림 2·3 생성 | CI + AI팀 |
| **D-1 · 1/5 12:00** | Writeup 자리표시자 채우기, 단어수 ≤2,000 확인, 3그림·커버 이미지, 커밋 SHA·repo URL 기입. `kit validate`·`kit artifacts`·테스트 최종 통과 | AI팀 |
| **D-1 · 1/5 18:00** | Kaggle Writeup 제출(Project Links에 repo) → **un-submit 금지**. `model_api`는 최종 후원 모델인지 확인 | **대표님**(제출 버튼) |
| **D-0 · 1/6 08:59** | 마감(변경 없음). 마감 직후 repo 공개 전환 | 대표님 |

시간대: 마감은 UTC 1/5 23:59 = KST 1/6 08:59. 안전 목표는 **1/5 22:00 KST까지 제출 완료**.

---

## 4. Stage 1 '상위 100팀' 글 심사 전략

**배점** — ①Insight & Failure Analysis 25 ②Engineering Reasoning 25 ③Cross-Model Generalizability 15 ④Efficiency & Scaling 20 ⑤Clarity & Visuals 15.

**순위 본질**: Stage 1은 100위 안에 들면 끝(자격 게이트)이다. 통과 최우선 조건은 ⓐ `kit check`/`artifacts` 자동검증 통과, ⓑ 5항목을 모두 다룬 2,000단어 이내 글, ⓒ 그림 3개. 그 위에서 순위는 Stage 2(은닉 56과제, 3회 평균, 점수·비용 Pareto, 최소 0.138).

**항목별 득점 문장 만들기**
- ① **실패 분석**: 우리 실패 라벨(게이트가 잡은 '파일 없음/형식 깨짐', 크리틱이 잡은 '단위 오류/코드 조항 오선택/도면 주기 오독/조기 종료')을 나누고, 어블레이션 표에 "X를 더했더니 dev 평균 A→B" 를 수치로. **실패한 아이디어도 1개 이상** 넣을 것(채점표가 명시).
- ② **공학적 추론**: 실제 dev 과제 하나를 골라 (지시문 읽기 → 도면·표 확인 → 코드 판·조항 → 코드로 계산·단위 → 독립 검산 → 형식에 맞춘 발행) 6단계 표로 에이전트 궤적과 비교. Critic이 재계산으로 잡은 실제 숫자 1개, 워커가 오독한 주기 1개를 인용.
- ③ **교차모델**: 같은 하네스로 2개 이상 모델(가능하면 다른 패밀리: Gemini Helium + Claude Opus 5.5 또는 GPT-OSS-120B)의 29과제 점수·토큰·비용 표. "모든 모델에 도움/한 모델만" 구분. `submission.yaml`은 단일 target만 커밋.
- ④ **효율·확장**: 그림 2(과제별 점수 vs 토큰 + 누적비용 대비 평균점수 곡선). 포화 지점, Critic 라운드 비용 비중, 남은 헤드룸. 100M 토큰 상한과 85M 소프트 캡 설명.
- ⑤ **명확성**: ML 연구자도 이해할 용어(0~1 점수, checks/rubric), 첫 문단에 headline finding. 6,000단어 덤프 금지(≤2,000).

**작성 규칙**
- 숫자는 `runs/*/results.json`에 실제로 있는 것만 적는다(자리표시자 `⟨…⟩`가 남은 채 제출 금지).
- 실행 못 한 과제는 지어내지 말고 "하드웨어 한계로 제외"라고 적는다(FAQ).
- dev 산출물을 만든 모델/judge(로컬 오픈웨이트 등)를 반드시 공개(FAQ 필수).

---

## 5. Docker 없이 `kit check` 돌리기 — GitHub Actions 구조

이 작업환경에는 Docker가 없다. `kit check`는 로컬 Docker 데몬이 필수(`DOCKER_HOST` 원격 불가)이므로 **GitHub Actions의 `ubuntu-latest` 러너(Docker 기본 설치)** 에서 돌린다. 워크플로: `.github/workflows/kit_check.yml`.

| 잡 | 언제 | 비밀값 | 하는 일 |
|---|---|---|---|
| `validate-and-tests` | push/PR마다 | 없음 | `pytest -q tests/` (목 평가자·목 모델 E2E 포함) → `kit validate` → (`artifacts/` 있으면) `kit artifacts` → 그림1 재생성 |
| `kit-check-local-model` | 수동(`local_model_api` 입력) | `MODEL_SECRET_NAME`(예 `GEMINI_API_KEY`) + 그 키 | 체크아웃 복사본의 `submission.yaml` `model_api`를 개인 모델(`gemini/<id>` 등)로 바꿔 커밋 → `kit check --cancel-test --env-file` → build→model→listen→smoke→mcp→cancel 통과 확인. 실패 시 `~/.cache/plebench` 로그 업로드 |
| `dev-set-personal-model` | 수동 | 위 + `HF_TOKEN`(+`JUDGE_*`) | `eval/run.py <repo> --env-file --trials N [--tasks ...]` → `artifacts/` 생성 → 아티팩트 업로드 |
| `kit-check-sponsored` | 수동(`local_model_api: sponsored`), **self-hosted 러너** | `VERTEXAI_PROJECT`·`MODEL_PROXY_KEY` | `kit/model_proxy/start.sh`로 후원 모델 프록시 띄우고 실제 `google-cloud/*`로 `kit check` |

주의사항
- **개인 모델로 돌린 `kit check`는 "ready to submit"을 보고하지 않는다**(local-only entry). 통과 확인은 build/listen/smoke/mcp/cancel 단계별 결과로 판단하고, 최종 확인은 `kit validate` + `kit artifacts` + `submission.yaml`의 후원 모델로 한다(FAQ 권장 순서 그대로).
- `eval/run.py`가 만든 `artifacts/`는 CI 체크아웃 안에만 생긴다 → 워크플로가 아티팩트로 올리고, 내려받아 저장소에 커밋한다(`git add -A && git commit`). **하네스를 바꾸면 반드시 재실행** — `manifest.json`이 하네스 파일 해시를 검사한다.
- 호스팅 러너 사양: 4 CPU·16GB RAM·14GB SSD. 무거운 MCP rubric 과제 12개는 이미지 ~17GB·RAM 12GB → 호스팅 러너에서 안 돌 수 있음. `--tasks`로 비-MCP 과제부터, 무거운 과제는 대표 PC(Docker) 또는 larger runner에서.
- GitHub Actions 무료 한도: 공개 repo는 무제한, 비공개는 월 2,000분 → 과제 실행 시간이 길면 공개 repo로 돌리거나(제출 전 repo는 비공개 가능) 시간을 아낀다.
- 비밀값은 절대 커밋하지 않는다. 워크플로는 `--env-file`로만 넘긴다.

---

## 6. dev 실행 비용 관리 (토큰 100M 상한)

- 하네스 env: `TOKEN_BUDGET`(기본 85M) `CONTEXT_TOKEN_LIMIT`(130k) `MAX_FIX_ROUNDS`(2) `REASONING_EFFORT` `MAX_OUTPUT_TOKENS`.
- dev에서는 `REASONING_EFFORT: "medium"`, `TOKEN_BUDGET: "15000000"` 정도로 낮춰 비용·시간을 줄이고, Writeup에 "dev는 짧게 돌렸고 제출 커밋은 6h·85M 예산"을 명시(FAQ가 허용).
- `tools/make_figures.py`가 잠정 가격표로 과제별 비용($)을 계산한다.
- 낮은 검증 순서: `gpt-oss-120b`($0.09/$0.36)나 `gemini-3.8-flash`로 절차 검증 → 최종 산출물은 target 모델 클래스로.

---

## 7. 대표님(계정 주인)만 할 수 있는 일 — 가입 후 건네주면 되는 것

1. **Kaggle**: 가입 → 대회 페이지에서 **Join** → 규칙 동의. (제출 버튼·Writeup 붙여넣기는 대표님)
2. **GitHub**: 저장소 하나 생성(권장 이름 `ple-site-verify-harness`, 비공개 가능) → 이 폴더 push. 비공개면 `https://github.com/apps/ple-submission/installations/new` 설치(마감 후 공개 전환).
3. **Hugging Face**: `https://huggingface.co/datasets/google/physical-engineerings-last-exam` 약관 동의 → read 토큰 발급.
4. **개인 모델 키 1개**(dev용, 예: Google AI Studio Gemini API 키) → Actions secrets(`MODEL_SECRET_NAME`, 그 키) 등록.
5. (선택) GCP 프로젝트 + 결제: `kit/model_proxy`로 후원 모델 로컬 검증용.
6. 1/5 최종 제출: Kaggle Writeup 붙여넣기 + repo URL/커밋 SHA + Project Links.

---

## 8. 리스크 & 대응

| 리스크 | 대응 |
|---|---|
| 6일이라는 시간 | dev 산출물은 비-MCP 과제부터 부분 실행 가능(누락 과제는 경고·0점, 제출은 가능). 최소 1과제 이상 유효한 `artifacts/`면 제출 자격 |
| 인코딩/개인정보 | 하네스는 비밀값을 저장하지 않음. 비밀값은 env로만. `env:`에 키 금지 |
| D-1 하네스 수정 후 artifacts 불일치 | 수정하면 `eval/run.py` 재실행 → `git add -A`로 한 커밋. README/LICENSE만 바뀌었으면 note로 통과 |
| 100M 토큰 상한 도달 | 85M 소프트 캡에서 추가 호출 중단, 남은 예산으로 final 요약 |
| 무거운 MCP 과제 CI 실패 | 호스팅 러너 대신 대표 PC Docker 또는 larger runner. MCP 과제는 검색·호출 경로만 목 테스트로 검증됨 |
| 모델별 API 차이 | reasoning_effort 패밀리별 기본값 적용, Claude는 temperature 등 금지 파라미터 미사용, 캐시 마커 적용 |

---

## 9. 변경 이력
- 2026-12-31: 최초 작성 (골격·테스트·CI·Writeup 초안·그림1).
