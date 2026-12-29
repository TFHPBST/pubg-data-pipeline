SELECT
    k.match_id,
    k.event_time,
    k.killer AS killer_id,
    k.victim AS victim_id,
    k.weapon AS weapon_id,
    k.distance_m,
    k.is_headshot,
    k.knocker AS knocker_id,
    k.finisher AS finisher_id,
    k.kill_type,
    (k.killer LIKE 'account.%' AND k.victim LIKE 'account.%') AS is_human_vs_human,
    (k.weapon LIKE 'Weap%') AS is_weapon_kill,
    m.match_created_at,
    m.loaded_at
FROM {{ source('pubg_raw', 'kills') }} AS k
INNER JOIN {{ ref('stg_matches') }} AS m
    ON m.match_id = k.match_id
