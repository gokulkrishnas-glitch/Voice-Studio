-- Optional ZIP package stored next to an export's full-length audio file:
-- full movie + each scene + every dialogue line + cue sheet.
ALTER TABLE exports ADD COLUMN package TEXT NOT NULL DEFAULT '';
