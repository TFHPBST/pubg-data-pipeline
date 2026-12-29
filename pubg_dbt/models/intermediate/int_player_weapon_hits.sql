-- 플레이어별 무기 구성 기반 기대 머리 명중 수 계산용 중간 모델
-- Grain: 사람 플레이어(attacker_id) 1명
WITH valid_human_hits AS (
    SELECT
        attacker_id,
        weapon_id,
        body_part
    FROM {{ ref('fct_gun_hits') }}
    WHERE is_valid_hit
      AND is_human_vs_human
),
weapon_hs_rate AS (
    SELECT
        weapon_id,
        avg((body_part = 'HeadShot')::int)::numeric AS weapon_hs_rate
    FROM valid_human_hits
    GROUP BY weapon_id
)
SELECT
    h.attacker_id AS account_id,
    count(*) AS valid_hits,
    count(*) FILTER (WHERE h.body_part = 'HeadShot') AS head_hits,
    sum(w.weapon_hs_rate) AS expected_head_hits
FROM valid_human_hits AS h
INNER JOIN weapon_hs_rate AS w
    ON w.weapon_id = h.weapon_id
GROUP BY h.attacker_id
