BEGIN;

ALTER TABLE finding_fingerprints
    ADD COLUMN IF NOT EXISTS status VARCHAR(20) NOT NULL DEFAULT 'pending';

ALTER TABLE finding_fingerprints
    ADD COLUMN IF NOT EXISTS github_comment_id VARCHAR(100);

COMMIT;
