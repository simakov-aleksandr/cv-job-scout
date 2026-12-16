-- JSON: the run's funnel, its drops by reason and the tokens per model. Empty when the run did not get to close.
ALTER TABLE runs ADD COLUMN metrics TEXT;
