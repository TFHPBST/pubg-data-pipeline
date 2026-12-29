-- 개인정보 보호 검증: dbt_marts 스키마의 분석 마트에는 원본 계정 식별자 컬럼이 없어야 함
SELECT table_name, column_name
FROM information_schema.columns
WHERE table_schema = 'dbt_marts'
  AND table_name LIKE 'mart_%'
  AND column_name IN ('account_id', 'killer_id', 'victim_id', 'attacker_id', 'player_name')
