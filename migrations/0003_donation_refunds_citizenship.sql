-- Donations: refunds reported by Razorpay, and the donor's "I am an Indian citizen" confirmation.
-- Apply with:  uv run pywrangler d1 migrations apply karshachamling --local   (or --remote)

ALTER TABLE donations ADD COLUMN refunded_paise INTEGER NOT NULL DEFAULT 0;
-- 0 for donations made before the form asked
ALTER TABLE donations ADD COLUMN indian_citizen INTEGER NOT NULL DEFAULT 0;
