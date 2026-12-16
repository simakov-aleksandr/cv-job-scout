-- A JSON list of the roles of a vacancy that offers several at once.
ALTER TABLE vacancies ADD COLUMN roles TEXT NOT NULL DEFAULT '[]';
