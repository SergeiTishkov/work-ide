"""tools/fetch_jobs_ch.py: the address of a posting (task 0127)."""
import fetch_jobs_ch


def _item(**extra):
    return {"title": "Senior Software Engineer", "company_name": "Acme AG", **extra}


def test_the_page_is_addressed_by_the_job_id_not_the_slug():
    """Measured 2026-12-07: the slug address answers 404 for an open posting."""
    job = "98cc7957-d19d-4e33-92e2-13f57fc69792"
    rec = fetch_jobs_ch._to_common_schema(_item(job_id=job, slug=f"{job}-senior-software-engineer"))
    assert rec["url"] == f"https://www.jobs.ch/en/vacancies/detail/{job}/"
    assert rec["external_id"] == job


def test_a_record_without_a_job_id_falls_back_to_the_slug_and_without_both_is_dropped():
    rec = fetch_jobs_ch._to_common_schema(_item(slug="abc-dev"))
    assert rec["url"] == "https://www.jobs.ch/en/vacancies/detail/abc-dev/"
    assert fetch_jobs_ch._to_common_schema(_item()) is None
