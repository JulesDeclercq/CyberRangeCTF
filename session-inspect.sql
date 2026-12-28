SELECT id, name, email, team_id FROM users WHERE id = 32 OR team_id = 6;
SELECT id, name, creator_id FROM teams;
SHOW TABLES LIKE 'crange%';
SELECT * FROM crange_launch;
SELECT * FROM crange_instance;
SELECT COUNT(*) AS audit_rows FROM crange_audit;
SELECT id, name FROM users WHERE id >= 26;