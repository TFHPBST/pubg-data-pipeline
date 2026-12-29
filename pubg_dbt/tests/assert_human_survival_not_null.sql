-- 불변 조건 1: 사람 플레이어의 생존 시간은 NULL이면 안 됨
SELECT match_id, player_key
FROM {{ ref('fct_player_match') }}
WHERE NOT is_bot
  AND time_survived_s IS NULL
