SELECT
    m.match_id,
    m.game_mode,
    m.map_name,
    m.created_at AS match_created_at,
    (m.created_at AT TIME ZONE 'UTC')::date AS match_date_utc,
    date_trunc('week', m.created_at AT TIME ZONE 'UTC')::date AS week_start_utc,
    coalesce(lm.loaded_at, m.created_at) AS loaded_at
FROM {{ source('pubg_raw', 'matches') }} AS m
LEFT JOIN {{ source('pubg_raw', 'loaded_matches') }} AS lm
    ON lm.match_id = m.match_id
