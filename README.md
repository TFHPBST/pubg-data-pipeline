# pubg-data-pipeline

PUBG 공개 API에서 경기 요약과 이벤트 로그(텔레메트리)를 수집해 PostgreSQL에 적재하고, 파일과 DB의 행 수와 품질 지표를 검증한 뒤 통계적으로 튀는 플레이어를 **검토 후보**로 뽑는 파이프라인입니다. 매일 21시에 자동으로 실행되며 코드 검사와 테스트는 GitHub Actions에서 돌아갑니다.

| 항목 | 값 (2026-12-23 기준) |
|---|---|
| 경기 | 3,735 |
| 참가 기록 | 358,492 |
| 사망 기록 | 355,041 |
| 총기 명중 (이벤트 로그) | 3,552,839 |
| 원본 이벤트 로그 | 약 8.21 GB (gzip, 3,738개) |
| processed 파일 | 약 1.51 GB |
| 매일 실행 시간 | 약 10분 (584.3초, 증분 적재 적용 전 기준) |
| 테스트 | 136개 (DB 통합 테스트 포함) |

- 분석 보고서 v2: [docs/analysis_report_v2.md](docs/analysis_report_v2.md) (v1: [docs/analysis_report.md](docs/analysis_report.md))
- 총기 명중 데이터 조사: [docs/gun_hits.md](docs/gun_hits.md)
- 데이터 규모와 실행 계획 기록: [docs/metrics.md](docs/metrics.md)
- 일일 무기 메타 리포트 예시: [docs/sample_daily_report.md](docs/sample_daily_report.md)

통계적으로 튀는 값은 부정행위의 증거가 아니라 **사람이 검토할 후보**로만 다룹니다. 실제 플레이어는 가명(`p_` + 계정 ID 해시 8자리)으로만 표시합니다.

## 구조

```mermaid
flowchart LR
    subgraph sched["매일 21시 (작업 스케줄러)"]
        bat["run_pipeline.bat"] --> dbup["docker compose up --wait"] --> pipe["pipeline.py"]
    end

    api["PUBG API"] --> collect
    pipe -->|1 내 경기| collect["collect.py<br/>수집, 분석 대상 판단, 파싱"]
    pipe -->|2 대기열| queue["queue_collect.py<br/>하루 예산, 호출 제한 1분 10회"]
    queue --> collect
    collect --> raw[("raw/<br/>원본 (이벤트 로그는 gzip)")]
    collect --> processed[("processed/<br/>JSONL")]
    pipe -->|3| load["load.py<br/>스키마·뷰 적용, 증분 COPY 적재"]
    processed --> load
    load --> pg[("PostgreSQL<br/>matches, participants, kills,<br/>gun_hits, player_queue,<br/>game_patches, loaded_matches")]
    pipe -->|4| seed["대기열 보충"]
    pipe -->|5| verify["검증<br/>파일 행 수 = DB 행 수<br/>품질 지표"]
    pipe -->|6| logs[("logs/<br/>실행 기록")]
    logs --> status["status.py"]
    pg --> analysis["analysis/<br/>지표 뷰, 무기 메타, 검토 후보"]
    pg --> daily["ai_daily_report.py<br/>변화 탐지 + 숫자 검증 AI 요약"]
    daily --> reports[("reports/<br/>일일 리포트")]
```

```mermaid
flowchart LR
    push["push, PR"] --> ci["GitHub Actions"]
    ci --> ruff["ruff 검사"]
    ruff --> pytest["pytest<br/>PostgreSQL 포함"]
```

### 실행 한 번에 일어나는 일

1. 시작 플레이어(`PUBG_PLAYER_NAME`)의 최근 경기를 수집합니다.
2. 수집 대기열에서 플레이어를 10명씩 꺼내 최근 경기를 수집합니다. players 호출 수는 `--queue-budget`으로, 한 명당 경기 수는 `--queue-match-limit`으로 정합니다. 실패한 플레이어는 하루에 한 번만 다시 시도하고 3번 실패하면 제외합니다.
3. `schema.sql`, `analysis/patch_seeds.sql`, 분석용 뷰를 적용한 뒤, `loaded_matches`의 콘텐츠 해시(SHA-256)로 신규·변경된 경기만 선별해 임시 스테이징 테이블 `COPY` → `INSERT ... ON CONFLICT DO UPDATE`로 적재합니다. 여러 번 실행해도 결과가 같습니다.
4. 새로 적재된 참가자를 대기열에 넣습니다.
5. 테이블마다 파일과 DB의 행 수를 비교하고 품질 지표를 계산합니다.
6. 상태(`ok`, `partial`, `verify_failed`, `quality_failed`, `error`), 처리 수, 건너뛴 사유, 품질 지표, 소요 시간을 `logs/pipeline_runs.jsonl`에 남기고 종료 코드로 알립니다.

## 데이터를 믿을 수 있게 하는 장치

- **허용 목록**: 모드, 경기 종류, 계정 형식, 명중 부위를 허용 목록으로 검사합니다. 처음 보는 값은 그 경기만 사유와 함께 건너뛰고 실행 기록에 남깁니다.
- **합계 확인**: 처리한 이벤트와 제외한 이벤트의 합이 전체와 다르면 멈춥니다.
- **DB 제약**: PK, FK, CHECK, 생성 컬럼
- **행 수 검증**: 실행마다 파일과 DB의 행 수를 비교합니다.
- **품질 지표**: 항상 0이어야 하는 값(사람의 생존 시간 NULL, AI의 생존 시간 기록)은 어긋나면 `quality_failed`로 알리고, 정상 범위가 없는 값(사망 거리 NULL 비율)은 기록해 추세를 봅니다.
- **원자적 저장**: 원본은 임시 파일에 끝까지 쓴 뒤 이름을 바꿉니다. 중간에 멈춰도 반쪽 파일이 캐시로 남지 않습니다.
- **재현**: 빈 DB에서 `python pipeline.py --reprocess` 한 번으로 테이블, 뷰, 데이터가 모두 다시 만들어집니다.

## 폴더 구조

- `pipeline.py`: 전체 실행 (수집, 대기열 수집, 적재, 검증, 실행 기록)
- `collect.py`: API 수집, 원본 캐시, 파싱, processed 저장
- `queue_collect.py`, `player_queue.py`: 수집 대기열과 하루 예산
- `rate_limit.py`: players 호출 제한 (1분 10회)
- `load.py`: 스키마·시드·뷰 적용, 증분 `COPY` 스테이징 적재
- `schema.sql`: 테이블 정의 (`matches`, `participants`, `kills`, `player_queue`, `gun_hits`, `game_patches`, `loaded_matches`)
- `analysis/`: 시드(`patch_seeds.sql`), 지표 뷰(`player_stats.sql`, `weapon_meta.sql`), 분석 쿼리
- `ai_daily_report.py`: 무기 비중 변화 자동 탐지와 숫자 검증을 거친 일일 리포트 생성
- `migrate_telemetry.py`: 기존 이벤트 로그를 gzip으로 옮기는 일회성 스크립트
- `status.py`: 실행 기록 요약
- `utils.py`: 초기 학습용 데이터 검증 함수 모음
- `tests/`: pytest 테스트

## 실행 방법

1. 패키지 설치

```
pip install -r requirements.txt
```

2. 환경 변수 설정 (키는 https://developer.pubg.com 에서 발급)

```
# Windows PowerShell (현재 터미널에서만 유지)
$env:PUBG_API_KEY="<your_api_key>"
$env:PUBG_PLAYER_NAME="<player_name>"
```

3. DB 실행 (아래 "개발 DB 실행" 참고)

4. 실행

```
python pipeline.py <player_name> --limit 20 --queue-budget 1 --queue-match-limit 15
```

| 옵션 | 뜻 |
|---|---|
| `--limit` | 시작 플레이어의 최근 경기 수 (기본 3) |
| `--queue-budget` | 대기열 수집의 players 호출 수 (기본 0 = 안 함) |
| `--queue-match-limit` | 대기열에서 수집한 한 명당 경기 수 (기본 3) |
| `--reprocess` | 새로 수집하지 않고 raw의 원본만 다시 처리 |
| `--full-load` | 증분 적재를 건너뛰고 processed 전체를 다시 적재 |
| `--candidates FILE` | 후보 파일의 계정들의 최근 경기 수집 |

테이블과 뷰는 실행할 때마다 자동으로 적용되므로 따로 만들 필요가 없습니다.

### 자동 실행 (Windows 작업 스케줄러)

```
schtasks /Create /TN "PUBG Pipeline" /TR "cmd.exe /c <프로젝트 경로>\run_pipeline.bat" /SC DAILY /ST 21:00
```

- bat 파일을 직접 지정하면 "액세스가 거부되었습니다"(0x80070005)로 시작되지 않을 수 있어 `cmd.exe /c`로 실행합니다.
- 작업 속성의 "예약된 시작 시간을 놓친 경우 가능한 대로 빨리 작업 시작"을 켜 두면 21시에 PC가 꺼져 있던 날도 다음에 켤 때 실행됩니다.
- `run_pipeline.bat`은 `PUBG_PLAYER_NAME`이 없으면 종료 코드 2, DB 컨테이너가 뜨지 않으면 3으로 끝납니다.

## 데이터

- `raw/`, `processed/`, `logs/`: 실제 플레이어 정보가 들어 있고 코드로 다시 만들 수 있으므로 저장소에 포함하지 않습니다. 실행 기록에는 DB 오류 메시지의 첫 줄만 남겨 실패한 행의 값(계정 정보)이 기록되지 않게 합니다.
- 연습용 데이터(`*.json`, `*.jsonl`, `*.csv`): `make_*.py`로 다시 생성할 수 있으므로 포함하지 않습니다.
- 분석 대상은 공식 배틀로얄 모드(solo, duo, squad와 각 fpp)입니다. 그 외는 건너뛰고 사유를 기록합니다.
  - tdm: 부활이 있는 팀 데스매치로, 경기 응답의 참가자 목록이 실제 참가자를 모두 담지 않음
  - zulu-fpp: 좀비를 상대하는 이벤트 모드
  - normal-squad, normal-duo: 커스텀 매치
  - 최종 순위가 0인 참가자가 있는 경기: 의미를 확인하지 못해 경기 단위로 건너뜀
- 총기 명중(`gun_hits`)은 이벤트 로그의 총기 피해를 저장합니다. 값의 조합으로 행이 구별되지 않아 PK는 (경기, 이벤트 로그 안의 순번)입니다. 피해량 0인 명중(기절한 사람에게 맞은 총알)도 저장하고 분석에서 제외합니다. 자세한 내용은 [docs/gun_hits.md](docs/gun_hits.md)에 있습니다.

### 개발 DB 실행 (Docker 필요)

1. `.env.example`을 복사해 `.env`를 만들고 비밀번호를 채웁니다.
2. PostgreSQL 16 컨테이너를 실행합니다.

```
docker compose up -d
docker compose exec db psql -U pubg -d pubg
```

DB는 `localhost:5433`으로 접속합니다. 데이터는 Docker 볼륨에 저장되어 컨테이너를 내려도 유지됩니다.

## 알려진 한계

- **증분 적재 개선 (실측 갱신 예정)**: 이전에는 매 실행마다 `processed/` 전체(355만+ `gun_hits`)를 메모리에 올려 `executemany`로 적재해 약 10분이 걸렸습니다(2026-12-23 기준 584.3초). 현재는 `loaded_matches` 해시 기반 증분 적재와 스트리밍 `COPY` 스테이징 적재로 전환했으며, 실DB 실행 시간은 다음 일일 실행 후 [docs/metrics.md](docs/metrics.md)에 기록합니다.
- **실행되지 않은 날을 알리지 못함**: 실행 기록은 실행된 날만 남습니다. PC가 꺼져 있어 실행되지 않은 날은 기록이 없고, 숫자를 맞춰 보다가 발견했습니다.
- **단일 PC 의존**: Windows 작업 스케줄러와 로컬 Docker에서만 돕니다.
- **표본의 치우침**: 시작 플레이어와 대기열이 고른 플레이어의 경기를 모읍니다. 2026-11-23 전후로 수집 방식이 바뀌어 경기의 성격이 다릅니다 (이후 AI가 포함된 경기가 들어옴).
- **인덱스 보류**: `next_batch`는 인덱스로 9.8 ms에서 0.08 ms까지 빨라지는 것을 확인했지만, 하루 호출 수가 적고 쓰기 비용이 있어 추가하지 않았습니다. 기준은 [docs/metrics.md](docs/metrics.md)에 있습니다.
- **가명화**: 같은 사람은 항상 같은 가명이 되므로 계정 ID를 아는 사람은 다시 연결할 수 있습니다. 익명화가 아닌 가명화입니다.

## AI 활용과 검증 방식

이 프로젝트는 Claude와 함께 설계하고 구현했습니다. AI의 답은 결론이 아니라 확인할 가설로 다룹니다.

- **예측 → 실행 → 망가뜨리기 → 설명**: 코드를 실행하기 전에 결과를 예측하고, 실행해 맞춰 본 뒤, 일부러 코드를 망가뜨려 어떤 테스트가 실패하는지 확인합니다. 내 말로 설명할 수 있을 때만 다음으로 넘어갑니다.
- **AI의 말을 데이터로 확인**: 마무리 킬이 헤드샷 비율을 부풀릴 것이라는 가설은 계산해 보니 반대였습니다. 공식 문서를 근거로 한 "플레이어당 최근 경기 최대 32개"는 실제 응답에서 280개까지 확인되어 수집 방식을 바꿨습니다.
- **AI에게 넘기지 않는 것**: API 키와 DB 비밀번호는 환경 변수로만 다루고 대화에 붙여 넣지 않습니다. 실제 계정 ID와 닉네임은 보여 주지 않고 가명으로만 결과를 확인합니다.

## 개발 환경

```
pip install -r requirements-dev.txt
ruff check .
ruff format --check .
pytest
```

DB 테스트는 `TEST_DATABASE_URL`(이름이 `_test`로 끝나는 DB)이 설정된 경우에만 실행됩니다. GitHub Actions에서는 PostgreSQL 16 서비스로 항상 실행되며 API 키 없이 돕니다.