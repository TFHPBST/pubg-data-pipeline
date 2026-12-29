-- Grain: 플레이어 계정 1명 (내부 조인용 account_id 포함, 외부 노출 마트에서는 player_key만 사용)
SELECT
    account_id,
    player_key,
    bool_or(is_bot) AS is_bot,
    min(match_created_at) AS first_seen_at,
    max(match_created_at) AS last_seen_at,
    count(DISTINCT match_id) AS matches_seen
FROM {{ ref('stg_participants') }}
GROUP BY account_id, player_key
