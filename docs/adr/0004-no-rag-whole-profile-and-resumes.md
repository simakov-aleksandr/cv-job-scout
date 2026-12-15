# No RAG: the candidate profile and resumes go into context whole

Triage and scoring read the candidate profile and every resume in full, with no chunking, embeddings or vector search. A candidate has a handful of resumes of a few thousand tokens each, so retrieval saves nothing and adds a way to fail: the fragment that matters may not be retrieved. Resumes are stored as text for this reason, and onboarding converts PDFs. Revisit this if candidates start keeping an order of magnitude more resumes.
