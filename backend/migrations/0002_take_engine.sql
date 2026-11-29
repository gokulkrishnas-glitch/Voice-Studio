-- Which engine rendered a generated take: 'chatterbox', or 'openai' (backup renderer).
ALTER TABLE takes ADD COLUMN engine TEXT NOT NULL DEFAULT '';
