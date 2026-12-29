-- Grain: 무기 코드 1종 (seed 매핑 우선, 신규 무기 자동 수용)
WITH observed AS (
    SELECT DISTINCT weapon_id FROM {{ ref('stg_kills') }}
    UNION
    SELECT DISTINCT weapon_id FROM {{ ref('stg_gun_hits') }}
),
mapped AS (
    SELECT
        weapon_id,
        weapon_name,
        weapon_group,
        is_gun_or_melee::boolean AS is_gun_or_melee
    FROM {{ ref('weapon_groups') }}
),
all_weapons AS (
    SELECT weapon_id FROM mapped
    UNION
    SELECT weapon_id FROM observed
)
SELECT
    a.weapon_id,
    coalesce(
        m.weapon_name,
        nullif(regexp_replace(regexp_replace(a.weapon_id, '^Weap', ''), '_C$', ''), ''),
        a.weapon_id
    ) AS weapon_name,
    coalesce(m.weapon_group, 'Other') AS weapon_group,
    coalesce(m.is_gun_or_melee, (a.weapon_id LIKE 'Weap%')) AS is_gun_or_melee
FROM all_weapons AS a
LEFT JOIN mapped AS m
    ON m.weapon_id = a.weapon_id
