{{
    config(
        materialized='incremental',
        incremental_strategy='delete+insert',
        unique_key=['match_id', 'event_index']
    )
}}
-- Grain: 총기 명중 이벤트 1발 (damage=0 원본 보존, 분석 마트에서 is_valid_hit 필터 적용)
SELECT
    match_id,
    event_index,
    event_time,
    attack_id,
    attacker_id,
    victim_id,
    weapon_id,
    body_part,
    damage,
    victim_dbno,
    through_wall,
    is_human_vs_human,
    is_valid_hit,
    match_created_at,
    loaded_at
FROM {{ ref('stg_gun_hits') }}
{% if is_incremental() %}
WHERE loaded_at >= (SELECT coalesce(max(loaded_at), '1970-01-01'::timestamptz) FROM {{ this }})
{% endif %}
