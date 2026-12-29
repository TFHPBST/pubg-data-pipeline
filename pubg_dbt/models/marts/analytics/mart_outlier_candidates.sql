-- Grain: 5경기 이상 & 사람 대상 유효 명중 100발 이상인 플레이어 1명 (가명 player_key만 노출)
-- 기존 analysis/candidates_v2.sql 대체 마트
WITH scored AS (
    SELECT
        ps.player_key,
        ps.matches_played,
        h.valid_hits,
        h.head_hits,
        round(h.expected_head_hits, 1) AS expected_head_hits,
        round(h.head_hits / nullif(h.expected_head_hits, 0), 2) AS head_ratio_vs_expected,
        round(
            (h.head_hits - h.expected_head_hits)
            / nullif(sqrt(greatest(h.expected_head_hits * (1 - h.expected_head_hits / h.valid_hits), 0)), 0),
            2
        ) AS z_score,
        ps.adj_kpm_m10
    FROM {{ ref('int_player_weapon_hits') }} AS h
    INNER JOIN {{ ref('dim_player') }} AS dp
        ON dp.account_id = h.account_id
    INNER JOIN {{ ref('mart_player_summary') }} AS ps
        ON ps.player_key = dp.player_key
    WHERE NOT dp.is_bot
      AND ps.matches_played >= 5
      AND h.valid_hits >= 100
)
SELECT
    player_key,
    matches_played,
    valid_hits,
    head_hits,
    expected_head_hits,
    head_ratio_vs_expected,
    z_score,
    adj_kpm_m10,
    CASE
        WHEN z_score >= 3.0 THEN 'review'
        WHEN z_score >= 2.0 THEN 'watch'
        ELSE 'normal'
    END AS candidate_tier
FROM scored
