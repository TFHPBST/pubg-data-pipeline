-- 불변 조건 2: AI 플레이어의 생존 시간은 항상 NULL이어야 함
SELECT match_id, player_key
FROM {{ ref('fct_player_match') }}
WHERE is_bot
  AND time_survived_s IS NOT NULL
