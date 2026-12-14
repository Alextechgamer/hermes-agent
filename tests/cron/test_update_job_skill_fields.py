"""update_job skill / skills field semantics (R143).

The gateway accepts both the legacy singular ``skill`` and the canonical
``skills`` list on a job update. A singular edit used to be merged over the
stored record and then lose to the stored ``skills`` list, so the job kept
running its old skill while the update reported success.
"""

from __future__ import annotations

import pytest


@pytest.fixture
def jobs(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    import cron.jobs as jobs_mod

    return jobs_mod


def _stored(jobs, job_id):
    job = jobs.get_job(job_id)
    return job["skill"], job["skills"]


def test_singular_skill_update_replaces_stored_list(jobs):
    job = jobs.create_job(prompt="p", schedule="every 5m", skills=["skill-a"])
    assert _stored(jobs, job["id"]) == ("skill-a", ["skill-a"])

    jobs.update_job(job["id"], {"skill": "skill-b"})

    assert _stored(jobs, job["id"]) == ("skill-b", ["skill-b"])


def test_singular_skill_update_replaces_multi_skill_list(jobs):
    job = jobs.create_job(prompt="p", schedule="every 5m", skills=["a", "b"])

    jobs.update_job(job["id"], {"skill": "c"})

    assert _stored(jobs, job["id"]) == ("c", ["c"])


@pytest.mark.parametrize("cleared", [None, ""])
def test_singular_skill_clear_empties_both_forms(jobs, cleared):
    job = jobs.create_job(prompt="p", schedule="every 5m", skills=["skill-a"])

    jobs.update_job(job["id"], {"skill": cleared})

    assert _stored(jobs, job["id"]) == (None, [])


@pytest.mark.parametrize("cleared", [None, []])
def test_plural_skills_clear_empties_both_forms(jobs, cleared):
    job = jobs.create_job(prompt="p", schedule="every 5m", skills=["skill-a"])

    jobs.update_job(job["id"], {"skills": cleared})

    assert _stored(jobs, job["id"]) == (None, [])


def test_plural_skills_update_replaces_list(jobs):
    job = jobs.create_job(prompt="p", schedule="every 5m", skills=["a"])

    jobs.update_job(job["id"], {"skills": ["b", "c"]})

    assert _stored(jobs, job["id"]) == ("b", ["b", "c"])


def test_consistent_singular_and_plural_are_accepted(jobs):
    job = jobs.create_job(prompt="p", schedule="every 5m", skills=["a"])

    jobs.update_job(job["id"], {"skill": "b", "skills": ["b", "c"]})

    assert _stored(jobs, job["id"]) == ("b", ["b", "c"])


def test_conflicting_singular_and_plural_are_rejected_without_writing(jobs):
    job = jobs.create_job(prompt="p", schedule="every 5m", skills=["a"])

    with pytest.raises(ValueError, match="Conflicting cron skill update"):
        jobs.update_job(job["id"], {"skill": "b", "skills": ["c"]})

    assert _stored(jobs, job["id"]) == ("a", ["a"])
