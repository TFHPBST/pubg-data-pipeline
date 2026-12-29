-- Grain: (week_start_utc, map_name, weapon_id)
-- Tableau 맵 필터 + 수집 시기(collection_era) 분리용 마트
WITH group_matches AS (
    SELECT
        week_start_utc,
        map_name,
        map_name_ko,
        collection_era,
        count(*) AS match_count
    FROM {{ ref('dim_match') }}
    GROUP BY week_start_utc, map_name, map_name_ko, collection_era
),
kill_counts AS (
    SELECT
        m.week_start_utc,
        m.map_name,
        m.collection_era,
        k.weapon_id,
        count(*) AS kills
    FROM {{ ref('fct_kills') }} AS k
    INNER JOIN {{ ref('dim_match') }} AS m
        ON m.match_id = k.match_id
    WHERE k.is_human_vs_human
      AND k.is_weapon_kill
    GROUP BY m.week_start_utc, m.map_name, m.collection_era, k.weapon_id
),
hit_counts AS (
    SELECT
        m.week_start_utc,
        m.map_name,
        m.collection_era,
        g.weapon_id,
        count(*) AS hits
    FROM {{ ref('fct_gun_hits') }} AS g
    INNER JOIN {{ ref('dim_match') }} AS m
        ON m.match_id = g.match_id
    WHERE g.is_human_vs_human
      AND g.is_valid_hit
    GROUP BY m.week_start_utc, m.map_name, m.collection_era, g.weapon_id
),
merged AS (
    SELECT
        coalesce(k.week_start_utc, h.week_start_utc) AS week_start_utc,
        coalesce(k.map_name, h.map_name) AS map_name,
        coalesce(k.collection_era, h.collection_era) AS collection_era,
        coalesce(k.weapon_id, h.weapon_id) AS weapon_id,
        coalesce(k.kills, 0) AS kills,
        coalesce(h.hits, 0) AS hits
    FROM kill_counts AS k
    FULL OUTER JOIN hit_counts AS h
        ON h.week_start_utc = k.week_start_utc
       AND h.map_name = k.map_name
       AND h.collection_era = k.collection_era
       AND h.weapon_id = k.weapon_id
)
SELECT
    mg.week_start_utc,
    mg.collection_era,
    mg.map_name,
    gm.map_name_ko,
    gm.match_count,
    mg.weapon_id,
    w.weapon_name,
    w.weapon_group,
    mg.kills,
    round(100.0 * mg.kills / nullif(sum(mg.kills) OVER grp, 0), 2) AS kill_share_pct,
    mg.hits,
    round(100.0 * mg.hits / nullif(sum(mg.hits) OVER grp, 0), 2) AS hit_share_pct
FROM merged AS mg
INNER JOIN group_matches AS gm
    ON gm.week_start_utc = mg.week_start_utc
   AND gm.map_name = mg.map_name
   AND gm.collection_era = mg.collection_era
LEFT JOIN {{ ref('dim_weapon') }} AS w
    ON w.weapon_id = mg.weapon_id
WINDOW grp AS (PARTITION BY mg.week_start_utc, mg.map_name, mg.collection_era)
