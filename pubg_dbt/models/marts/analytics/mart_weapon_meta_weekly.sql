-- Grain: (week_start_utc, weapon_id)
-- Tableau 주별 무기 메타 대시보드 직결 마트 (account_id 미포함)
WITH week_matches AS (
    SELECT
        week_start_utc,
        count(*) AS match_count
    FROM {{ ref('dim_match') }}
    GROUP BY week_start_utc
),
kill_counts AS (
    SELECT
        m.week_start_utc,
        k.weapon_id,
        count(*) AS kills
    FROM {{ ref('fct_kills') }} AS k
    INNER JOIN {{ ref('dim_match') }} AS m
        ON m.match_id = k.match_id
    WHERE k.is_human_vs_human
      AND k.is_weapon_kill
    GROUP BY m.week_start_utc, k.weapon_id
),
hit_counts AS (
    SELECT
        m.week_start_utc,
        g.weapon_id,
        count(*) AS hits
    FROM {{ ref('fct_gun_hits') }} AS g
    INNER JOIN {{ ref('dim_match') }} AS m
        ON m.match_id = g.match_id
    WHERE g.is_human_vs_human
      AND g.is_valid_hit
    GROUP BY m.week_start_utc, g.weapon_id
),
merged AS (
    SELECT
        coalesce(k.week_start_utc, h.week_start_utc) AS week_start_utc,
        coalesce(k.weapon_id, h.weapon_id) AS weapon_id,
        coalesce(k.kills, 0) AS kills,
        coalesce(h.hits, 0) AS hits
    FROM kill_counts AS k
    FULL OUTER JOIN hit_counts AS h
        ON h.week_start_utc = k.week_start_utc
       AND h.weapon_id = k.weapon_id
)
SELECT
    mg.week_start_utc,
    wm.match_count,
    mg.weapon_id,
    w.weapon_name,
    w.weapon_group,
    mg.kills,
    round(100.0 * mg.kills / nullif(sum(mg.kills) OVER wk, 0), 2) AS kill_share_pct,
    mg.hits,
    round(100.0 * mg.hits / nullif(sum(mg.hits) OVER wk, 0), 2) AS hit_share_pct,
    round(100.0 * mg.kills / nullif(mg.hits, 0), 2) AS kills_per_100_hits
FROM merged AS mg
INNER JOIN week_matches AS wm
    ON wm.week_start_utc = mg.week_start_utc
LEFT JOIN {{ ref('dim_weapon') }} AS w
    ON w.weapon_id = mg.weapon_id
WINDOW wk AS (PARTITION BY mg.week_start_utc)
