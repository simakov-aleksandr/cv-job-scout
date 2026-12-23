"""`python -m cv_job_scout`: the same as the `cv-job-scout` command."""

import sys

from cv_job_scout.cli import main

if __name__ == "__main__":
    sys.exit(main())
