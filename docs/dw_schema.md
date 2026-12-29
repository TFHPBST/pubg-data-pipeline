# DW/DM 스타 스키마 및 `dbt` 모델 설계 (`pubg_dbt`)

기존 `public` 스키마의 정규화 OLTP 7테이블에서 분석·시각화(Tableau)용 **스타 스키마(DW/DM)**로 확장하기 위한 `dbt` 프로젝트입니다.

## 계층 구조

- **`dbt_staging` (`view`)**: 원천 테이블 컬럼명 표준화, UTC 날짜·주차 파생, 가명(`player_key`) 생성, 플래그(`is_human_vs_human`, `is_valid_hit`) 부여
- **`dbt_intermediate` (`view`)**: `int_player_weapon_hits` (무기 구성 기반 기대 머리 명중 수 계산)
- **`dbt_core` (`table` / `incremental`)**:
  - Dimensions: `dim_match`, `dim_player`, `dim_weapon`, `dim_patch`, `dim_date`
  - Facts (`incremental`, `delete+insert`): `fct_player_match`, `fct_kills`, `fct_gun_hits`
- **`dbt_marts` (`table`, Tableau 직결)**:
  - `mart_weapon_meta_weekly`: 주별 무기 비중 + 명중 100발당 킬 전환율
  - `mart_weapon_meta_weekly_map`: 주·맵·수집 시기(`collection_era`)별 무기 비중
  - `mart_weapon_patch_compare`: 패치 전후 14일 비교 + 명중당 킬 전환율
  - `mart_player_summary`: 사람 플레이어 성과 + Empirical Bayes 보정 KPM (`m=5,10,20`)
  - `mart_outlier_candidates`: 5경기+ · 사람 명중 100발+ 대상 `z` 점수 검토 후보 (`review / watch / normal`)
- **`dbt_snapshots` (`snapshot`, SCD Type 2)**: `snap_player_name` (플레이어 닉네임 변경 이력)

## 핵심 설계 결정

1. **Fact 보존 + DM 필터**: `fct_gun_hits`는 `damage = 0`(기절 사격) 행을 삭제하지 않고 `is_valid_hit = false`로 보존합니다. 지표 기준이 바뀌어도 Fact를 다시 적재하지 않아도 됩니다.
2. **Grain 분리**: 사망 1건(`fct_kills`)과 명중 1발(`fct_gun_hits`, 약 1:10)을 합치지 않아 fan-out 중복 집계를 원천 차단합니다.
3. **개인정보 격리**: `account_id`는 `dbt_core` 내부 조인에만 쓰고, `dbt_marts`는 가명(`player_key`)만 노출합니다. (`assert_marts_no_raw_account_id.sql`로 자동 검증)
4. **신규 무기 자동 수용**: `dim_weapon`은 `seeds/weapon_groups.csv`와 실제 관측 무기를 `UNION`해 신규 무기가 추가되어도 FK 테스트가 깨지지 않습니다.

## 실행 방법 (로컬 PostgreSQL)

```powershell
# 1. profiles.yml 생성 (비밀번호는 .env / 환경 변수로만 주입)
Copy-Item pubg_dbt/profiles.yml.example pubg_dbt/profiles.yml

# 2. .env 환경 변수를 현재 터미널에 로드
Get-Content .env | ForEach-Object {
  if ($_ -match '^([^#=]+)=(.*)$') {
    Set-Item -Path "env:$($matches[1].Trim())" -Value $matches[2].Trim()
  }
}

# 3. 연결 확인 -> 전체 빌드(seed + run + snapshot + test) -> 리니지 문서
cd pubg_dbt
dbt debug --profiles-dir .
dbt build --profiles-dir .
dbt docs generate --profiles-dir .
dbt docs serve --profiles-dir .
```
