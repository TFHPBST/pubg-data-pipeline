{{
    config(
        materialized='incremental',
        incremental_strategy='delete+insert',
        unique_key=['match_id', 'account_id']
    )
}}
-- Grain: (경기, 참가자) 1건
SELECT
    match_id,
    account_id,
    player_key,
    kills,
    headshot_kills,
    damage_dealt,
    longest_kill_m,
    time_survived_s,
    win_place,
    is_bot,
    match_created_at,
    loaded_at
FROM {{ ref('stg_participants') }}
{% if is_incremental() %}
WHERE loaded_at >= (SELECT coalesce(max(loaded_at), '1970-01-01'::timestamptz) FROM {{ this }})
{% endif %}
