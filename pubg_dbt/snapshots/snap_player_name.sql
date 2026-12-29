{% snapshot snap_player_name %}

{{
    config(
        target_schema='dbt_snapshots',
        unique_key='account_id',
        strategy='check',
        check_cols=['player_name']
    )
}}

-- SCD Type 2 실습: 플레이어의 닉네임 변경 이력을 dbt_valid_from / dbt_valid_to로 추적
-- 참가자당 최신 경기 기준 1행만 뽑아 unique_key='account_id' 유일성을 보장
SELECT DISTINCT ON (account_id)
    account_id,
    player_key,
    player_name
FROM {{ ref('stg_participants') }}
WHERE NOT is_bot
ORDER BY account_id, match_created_at DESC, match_id DESC

{% endsnapshot %}
