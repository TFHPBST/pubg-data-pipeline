-- 주별 총기·근접 킬 비중 합계는 반올림 오차(0.15%p) 범위 내에서 100%여야 함
SELECT
    week_start_utc,
    sum(kill_share_pct) AS total_pct
FROM {{ ref('mart_weapon_meta_weekly') }}
WHERE kills > 0
GROUP BY week_start_utc
HAVING abs(sum(kill_share_pct) - 100.0) > 0.15
