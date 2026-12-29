-- Grain: (version, weapon_id)
-- 패치 적용일 전 14일 vs 다음 날부터 14일 (적용일 당일 제외) 비교 + 명중당 킬 전환율 포함
WITH windowed_matches AS (
    SELECT
        p.version,
        CASE
            WHEN m.match_created_at < p.before_end_utc THEN 'before'
            ELSE 'after'
        END AS side,
        m.match_id
    FROM {{ ref('dim_patch') }} AS p
    INNER JOIN {{ ref('dim_match') }} AS m
        ON (m.match_created_at >= p.before_start_utc AND m.match_created_at < p.before_end_utc)
        OR (m.match_created_at >= p.after_start_utc AND m.match_created_at < p.after_end_utc)
),
match_totals AS (
    SELECT version, side, count(*) AS matches
    FROM windowed_matches
    GROUP BY version, side
),
kills_agg AS (
    SELECT wm.version, wm.side, k.weapon_id, count(*) AS kills
    FROM windowed_matches AS wm
    INNER JOIN {{ ref('fct_kills') }} AS k
        ON k.match_id = wm.match_id
    WHERE k.is_human_vs_human
      AND k.is_weapon_kill
    GROUP BY wm.version, wm.side, k.weapon_id
),
hits_agg AS (
    SELECT wm.version, wm.side, g.weapon_id, count(*) AS hits
    FROM windowed_matches AS wm
    INNER JOIN {{ ref('fct_gun_hits') }} AS g
        ON g.match_id = wm.match_id
    WHERE g.is_human_vs_human
      AND g.is_valid_hit
    GROUP BY wm.version, wm.side, g.weapon_id
),
kill_totals AS (
    SELECT version, side, sum(kills) AS total_kills FROM kills_agg GROUP BY version, side
),
hit_totals AS (
    SELECT version, side, sum(hits) AS total_hits FROM hits_agg GROUP BY version, side
),
merged AS (
    SELECT
        coalesce(k.version, h.version) AS version,
        coalesce(k.side, h.side) AS side,
        coalesce(k.weapon_id, h.weapon_id) AS weapon_id,
        coalesce(k.kills, 0) AS kills,
        coalesce(h.hits, 0) AS hits
    FROM kills_agg AS k
    FULL OUTER JOIN hits_agg AS h
        ON h.version = k.version AND h.side = k.side AND h.weapon_id = k.weapon_id
),
enriched AS (
    SELECT
        mg.version,
        mg.side,
        mg.weapon_id,
        mg.kills,
        mg.hits,
        100.0 * mg.kills / nullif(kt.total_kills, 0) AS kill_share_pct,
        100.0 * mg.hits / nullif(ht.total_hits, 0) AS hit_share_pct,
        100.0 * mg.kills / nullif(mg.hits, 0) AS kills_per_100_hits
    FROM merged AS mg
    LEFT JOIN kill_totals AS kt ON kt.version = mg.version AND kt.side = mg.side
    LEFT JOIN hit_totals AS ht ON ht.version = mg.version AND ht.side = mg.side
)
SELECT
    e.version,
    e.weapon_id,
    w.weapon_name,
    w.weapon_group,
    coalesce(max(mb.matches), 0) AS matches_before,
    coalesce(max(ma.matches), 0) AS matches_after,
    coalesce(sum(e.kills) FILTER (WHERE e.side = 'before'), 0) AS kills_before,
    coalesce(sum(e.kills) FILTER (WHERE e.side = 'after'), 0) AS kills_after,
    coalesce(sum(e.hits) FILTER (WHERE e.side = 'before'), 0) AS hits_before,
    coalesce(sum(e.hits) FILTER (WHERE e.side = 'after'), 0) AS hits_after,
    round(coalesce(max(e.kill_share_pct) FILTER (WHERE e.side = 'before'), 0), 2) AS kill_share_before_pct,
    round(coalesce(max(e.kill_share_pct) FILTER (WHERE e.side = 'after'), 0), 2) AS kill_share_after_pct,
    round(
        coalesce(max(e.kill_share_pct) FILTER (WHERE e.side = 'after'), 0)
        - coalesce(max(e.kill_share_pct) FILTER (WHERE e.side = 'before'), 0),
        2
    ) AS kill_diff_pctp,
    round(coalesce(max(e.hit_share_pct) FILTER (WHERE e.side = 'before'), 0), 2) AS hit_share_before_pct,
    round(coalesce(max(e.hit_share_pct) FILTER (WHERE e.side = 'after'), 0), 2) AS hit_share_after_pct,
    round(max(e.kills_per_100_hits) FILTER (WHERE e.side = 'before'), 2) AS kills_per_100_hits_before,
    round(max(e.kills_per_100_hits) FILTER (WHERE e.side = 'after'), 2) AS kills_per_100_hits_after
FROM enriched AS e
LEFT JOIN match_totals AS mb ON mb.version = e.version AND mb.side = 'before'
LEFT JOIN match_totals AS ma ON ma.version = e.version AND ma.side = 'after'
LEFT JOIN {{ ref('dim_weapon') }} AS w ON w.weapon_id = e.weapon_id
GROUP BY e.version, e.weapon_id, w.weapon_name, w.weapon_group
