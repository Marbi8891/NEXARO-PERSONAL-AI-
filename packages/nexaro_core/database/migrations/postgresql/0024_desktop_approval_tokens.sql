-- Sustituye el código manual por un token opaco de aprobación enviado en un enlace de un solo uso.
ALTER TABLE desktop_pairings RENAME COLUMN user_code_hash TO approval_token_hash;
