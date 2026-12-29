{{
    config(
        materialized='incremental',
        incremental_strategy='delete+insert',
        unique_key=['match_id', 'victim_id', 'event_time']
    )
}}
-- Grain: 사망 이벤트 1건
SELECT
    match_id,
    event_time,
    killer_id,
    victim_id,
    weapon_id,
    distance_m,
    is_headshot,
    knocker_id,
    finisher_id,
    kill_type,
    is_human_vs_human,
    is_weapon_kill,
    match_created_at,
    loaded_at
FROM {{ ref('stg_kills') }}
{% if is_incremental() %}
WHERE loaded_at >= (SELECT coalesce(max(loaded_at), '1970-01-01'::timestamptz) FROM {{ this }})
{% endif %}
