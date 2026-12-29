-- Grain: 사람 플레이어 1명 (가명 player_key만 노출)
-- 기존 analysis/player_stats.sql + adjusted_kpm.sql 통합 마트
WITH played AS (
    SELECT
        account_id,
        player_key,
        count(*) AS matches_played
    FROM {{ ref('fct_player_match') }}
    WHERE NOT is_bot
    GROUP BY account_id, player_key
),
kill_stats AS (
    SELECT
        killer_id AS account_id,
        count(*) AS human_kills,
        count(*) FILTER (WHERE is_headshot) AS headshot_kills,
        percentile_cont(0.5) WITHIN GROUP (ORDER BY distance_m) AS median_distance_m,
        max(distance_m) AS max_distance_m,
        count(*) FILTER (WHERE kill_type <> 'finished') AS own_kills,
        count(*) FILTER (WHERE kill_type <> 'finished' AND is_headshot) AS own_headshots,
        count(*) FILTER (WHERE kill_type = 'finished') AS finished_kills
    FROM {{ ref('fct_kills') }}
    WHERE is_human_vs_human
    GROUP BY killer_id
),
base AS (
    SELECT
        p.player_key,
        p.matches_played,
        coalesce(k.human_kills, 0) AS human_kills,
        coalesce(k.headshot_kills, 0) AS headshot_kills,
        coalesce(k.own_kills, 0) AS own_kills,
        coalesce(k.own_headshots, 0) AS own_headshots,
        coalesce(k.finished_kills, 0) AS finished_kills,
        k.median_distance_m,
        k.max_distance_m
    FROM played AS p
    LEFT JOIN kill_stats AS k
        ON k.account_id = p.account_id
),
prior AS (
    SELECT sum(human_kills)::numeric / nullif(sum(matches_played), 0) AS prior_kpm
    FROM base
)
SELECT
    b.player_key,
    b.matches_played,
    b.human_kills,
    b.headshot_kills,
    round(b.headshot_kills::numeric / nullif(b.human_kills, 0), 3) AS headshot_ratio,
    round(b.human_kills::numeric / nullif(b.matches_played, 0), 2) AS kills_per_match,
    round((b.human_kills + 5 * pr.prior_kpm) / (b.matches_played + 5), 2) AS adj_kpm_m5,
    round((b.human_kills + 10 * pr.prior_kpm) / (b.matches_played + 10), 2) AS adj_kpm_m10,
    round((b.human_kills + 20 * pr.prior_kpm) / (b.matches_played + 20), 2) AS adj_kpm_m20,
    b.median_distance_m,
    b.max_distance_m,
    b.own_kills,
    round(b.own_headshots::numeric / nullif(b.own_kills, 0), 3) AS own_hs_ratio,
    round(b.finished_kills::numeric / nullif(b.human_kills, 0), 3) AS finished_share
FROM base AS b
CROSS JOIN prior AS pr
