SELECT
    g.match_id,
    g.event_index,
    g.event_time,
    g.attack_id,
    g.attacker AS attacker_id,
    g.victim AS victim_id,
    g.weapon AS weapon_id,
    g.body_part,
    g.damage,
    g.victim_dbno,
    g.through_wall,
    (g.attacker LIKE 'account.%' AND g.victim LIKE 'account.%') AS is_human_vs_human,
    (g.damage > 0) AS is_valid_hit,
    m.match_created_at,
    m.loaded_at
FROM {{ source('pubg_raw', 'gun_hits') }} AS g
INNER JOIN {{ ref('stg_matches') }} AS m
    ON m.match_id = g.match_id
