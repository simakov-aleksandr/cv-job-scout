-- The vacancy a duplicate repeats, as triage decided.
ALTER TABLE vacancies ADD COLUMN duplicate_of TEXT REFERENCES vacancies (key);
CREATE INDEX vacancies_by_original ON vacancies (duplicate_of);
