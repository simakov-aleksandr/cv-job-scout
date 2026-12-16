-- The earlier vacancy that triage found this one to be a duplicate of.
ALTER TABLE vacancies ADD COLUMN duplicate_of TEXT REFERENCES vacancies (key);
CREATE INDEX vacancies_by_duplicate_of ON vacancies (duplicate_of);
