-- Grain: UTC 날짜 1일 (시계열 누락일 방지 및 Tableau 달력 조인용)
WITH bounds AS (
    SELECT
        coalesce(min(match_date_utc), CURRENT_DATE) AS min_date,
        coalesce(max(match_date_utc), CURRENT_DATE) AS max_date
    FROM {{ ref('stg_matches') }}
),
spine AS (
    SELECT gs::date AS date_day
    FROM bounds,
         generate_series(bounds.min_date, bounds.max_date, interval '1 day') AS gs
)
SELECT
    s.date_day,
    date_trunc('week', s.date_day)::date AS week_start_utc,
    date_trunc('month', s.date_day)::date AS month_start_utc,
    extract(isodow FROM s.date_day)::int AS iso_day_of_week,
    (extract(isodow FROM s.date_day)::int IN (6, 7)) AS is_weekend,
    p.version AS patch_version
FROM spine AS s
LEFT JOIN {{ ref('dim_patch') }} AS p
    ON p.pc_live_date = s.date_day
