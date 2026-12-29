SELECT
    p.match_id,
    p.account_id,
    'p_' || left(md5(p.account_id), 16) AS player_key,
    p.player_name,
    p.kills,
    p.headshot_kills,
    p.damage_dealt,
    p.longest_kill_m,
    p.time_survived_s,
    p.win_place,
    p.is_bot,
    m.match_created_at,
    m.loaded_at
FROM {{ source('pubg_raw', 'participants') }} AS p
INNER JOIN {{ ref('stg_matches') }} AS m
    ON m.match_id = p.match_id
