-- 무기 메타 지표: 패치마다 무기 사용 변화를 자동으로 다시 계산하기 위한 뷰와 마트
-- game_patches 테이블 정의는 schema.sql, 시드 데이터는 analysis/patch_seeds.sql
-- 계정 ID는 결과에 나오지 않음 (무기·주·패치 단위 집계만)

-- 1. 주별 무기 비중: 사람이 사람에게 낸 총기·근접 킬과 명중(피해량 > 0) 기준
-- FK와 허용 목록으로 victim 존재가 보장되므로 participants 조인 대신 LIKE 필터를 써
-- temp 디스크 스필과 2회 풀 스캔을 제거함
CREATE OR REPLACE VIEW weapon_meta_weekly AS
WITH human_kills AS (
    SELECT date_trunc('week', m.created_at AT TIME ZONE 'UTC')::date AS week_start, k.weapon
    FROM kills k
    JOIN matches m ON m.match_id = k.match_id
    WHERE k.killer LIKE 'account.%'
      AND k.victim LIKE 'account.%'
      AND k.weapon LIKE 'Weap%'
),
human_hits AS (
    SELECT date_trunc('week', m.created_at AT TIME ZONE 'UTC')::date AS week_start, g.weapon
    FROM gun_hits g
    JOIN matches m ON m.match_id = g.match_id
    WHERE g.attacker LIKE 'account.%'
      AND g.victim LIKE 'account.%'
      AND g.damage > 0
),
kill_counts AS (
    SELECT week_start, weapon, count(*) AS kills FROM human_kills GROUP BY 1, 2
),
hit_counts AS (
    SELECT week_start, weapon, count(*) AS hits FROM human_hits GROUP BY 1, 2
),
merged AS (
    SELECT coalesce(k.week_start, h.week_start) AS week_start,
           coalesce(k.weapon, h.weapon)         AS weapon,
           coalesce(k.kills, 0)                 AS kills,
           coalesce(h.hits, 0)                  AS hits
    FROM kill_counts k
    FULL JOIN hit_counts h ON h.week_start = k.week_start AND h.weapon = k.weapon
)
SELECT week_start,
       weapon,
       kills,
       round(100.0 * kills / NULLIF(sum(kills) OVER w, 0), 2) AS kill_share_pct,
       hits,
       round(100.0 * hits  / NULLIF(sum(hits)  OVER w, 0), 2) AS hit_share_pct
FROM merged
WINDOW w AS (PARTITION BY week_start);

-- 1-1. 사전 집계 마트: 매 조회마다 수백만 행 gun_hits 스캔을 피하기 위한 Materialized View
-- 적재 변경이 있을 때 load.py가 REFRESH MATERIALIZED VIEW CONCURRENTLY로 갱신
CREATE MATERIALIZED VIEW IF NOT EXISTS weapon_meta_weekly_mv AS
SELECT week_start, weapon, kills, kill_share_pct, hits, hit_share_pct
FROM weapon_meta_weekly;

CREATE UNIQUE INDEX IF NOT EXISTS ux_weapon_meta_weekly_mv
    ON weapon_meta_weekly_mv (week_start, weapon);

-- 2. 패치 전후 비교: 적용일 전 14일 vs 적용일 다음 날부터 14일 (적용일은 점검 시간이 섞여 제외)
CREATE OR REPLACE VIEW weapon_patch_compare AS
WITH windowed AS (
    SELECT p.version,
           CASE
               WHEN m.created_at < (p.pc_live_date::timestamp AT TIME ZONE 'UTC') THEN 'before'
               ELSE 'after'
           END AS side,
           k.match_id,
           k.weapon
    FROM game_patches p
    JOIN matches m
      ON (m.created_at >= ((p.pc_live_date - 14)::timestamp AT TIME ZONE 'UTC')
          AND m.created_at <  (p.pc_live_date::timestamp AT TIME ZONE 'UTC'))
      OR (m.created_at >= ((p.pc_live_date + 1)::timestamp AT TIME ZONE 'UTC')
          AND m.created_at <  ((p.pc_live_date + 15)::timestamp AT TIME ZONE 'UTC'))
    JOIN kills k ON k.match_id = m.match_id
    WHERE k.killer LIKE 'account.%'
      AND k.victim LIKE 'account.%'
      AND k.weapon LIKE 'Weap%'
),
sample AS (
    SELECT version, side, count(DISTINCT match_id) AS matches, count(*) AS total_kills
    FROM windowed GROUP BY 1, 2
),
shares AS (
    SELECT w.version, w.side, w.weapon,
           count(*) AS kills,
           100.0 * count(*) / max(s.total_kills) AS share_pct
    FROM windowed w
    JOIN sample s ON s.version = w.version AND s.side = w.side
    GROUP BY 1, 2, 3
)
SELECT sh.version,
       sh.weapon,
       max(sb.matches)                                         AS matches_before,
       max(sa.matches)                                         AS matches_after,
       coalesce(sum(sh.kills) FILTER (WHERE sh.side = 'before'), 0) AS kills_before,
       coalesce(sum(sh.kills) FILTER (WHERE sh.side = 'after'), 0)  AS kills_after,
       round(coalesce(max(sh.share_pct) FILTER (WHERE sh.side = 'before'), 0), 2) AS share_before_pct,
       round(coalesce(max(sh.share_pct) FILTER (WHERE sh.side = 'after'), 0), 2)  AS share_after_pct,
       round(coalesce(max(sh.share_pct) FILTER (WHERE sh.side = 'after'), 0)
           - coalesce(max(sh.share_pct) FILTER (WHERE sh.side = 'before'), 0), 2) AS diff_pctp
FROM shares sh
LEFT JOIN sample sb ON sb.version = sh.version AND sb.side = 'before'
LEFT JOIN sample sa ON sa.version = sh.version AND sa.side = 'after'
GROUP BY sh.version, sh.weapon;
