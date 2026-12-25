"""How GitHub's answers are read. The payloads are cut down from real responses."""

from __future__ import annotations

import pytest

from liveyet.probe import HttpProbe


def probe_answering(monkeypatch, reply):
    probe = HttpProbe("owner/app", "token")
    monkeypatch.setattr(probe, "_github", lambda path, body=None: reply)
    return probe


def test_a_merged_pull_request(monkeypatch):
    reply = {
        "data": {
            "repository": {
                "defaultBranchRef": {"name": "main"},
                "pullRequest": {
                    "state": "MERGED",
                    "baseRefName": "main",
                    "mergeCommit": {"oid": "f4be05a83be770c8c9781088508275170396b411"},
                },
            }
        }
    }
    pr = probe_answering(monkeypatch, reply).pull_request(7)
    assert (pr.state, pr.base, pr.default_branch) == ("MERGED", "main", "main")
    assert pr.merge_commit == "f4be05a83be770c8c9781088508275170396b411"


def test_an_open_pull_request_has_no_merge_commit(monkeypatch):
    pr = {"state": "OPEN", "baseRefName": "main", "mergeCommit": None}
    reply = {"data": {"repository": {"defaultBranchRef": {"name": "main"}, "pullRequest": pr}}}
    assert probe_answering(monkeypatch, reply).pull_request(7).merge_commit is None


def test_a_pull_request_that_does_not_exist(monkeypatch):
    """GraphQL answers 200 with a null pull request and an `errors` list."""
    reply = {"data": {"repository": {"pullRequest": None}}, "errors": [{"type": "NOT_FOUND"}]}
    assert probe_answering(monkeypatch, reply).pull_request(7) is None


def test_runs_come_back_newest_first_and_in_flight_is_empty(monkeypatch):
    reply = {
        "workflow_runs": [
            {
                "conclusion": "success",
                "head_sha": "a" * 40,
                "run_started_at": "2026-12-01T10:00:00Z",
            },
            {"conclusion": None, "head_sha": "b" * 40, "run_started_at": "2026-12-02T10:00:00Z"},
        ]
    }
    runs = probe_answering(monkeypatch, reply).runs("deploy.yml")
    assert [(r.conclusion, r.head_sha[0]) for r in runs] == [("", "b"), ("success", "a")]


def test_a_workflow_that_does_not_exist_has_no_runs(monkeypatch):
    assert probe_answering(monkeypatch, None).runs("nope.yml") == []


@pytest.mark.parametrize(
    "status, expected",
    [("ahead", True), ("identical", True), ("behind", False), ("diverged", False)],
)
def test_contains_reads_the_compare_status(monkeypatch, status, expected):
    assert probe_answering(monkeypatch, {"status": status}).contains("a", "b") is expected


def test_a_commit_github_does_not_know(monkeypatch):
    assert probe_answering(monkeypatch, None).contains("a", "b") is None
