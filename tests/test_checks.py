"""The four steps, against a fake world.

The scenarios come from the gate this tool was lifted out of. Each one happened: a green
pull request left open, a build cancelled by the next merge, a service still on the old
commit.
"""

from __future__ import annotations

import pytest

from liveyet.checks import BUILT, DEPLOYED, LIVE, MERGED, PullRequest, Run, check, exit_code

MERGE = "9a2e7e910eff88f2974909a581f0ef1e336be633"
NEWER = "7b24b9050dc5290935db2ce7a82d5261461e8682"
OLDER = "6e18925ef86067e3afd99994d46c0b7064883f76"
URL = "https://app.example/version"


class FakeProbe:
    """A world where everything shipped, unless a test says otherwise.

    `history` lists commits oldest first. A commit contains every commit before it.
    """

    def __init__(
        self,
        *,
        state="MERGED",
        base="main",
        builds=("success",),
        deploys=(("success", NEWER),),
        body=f'{{"commit": "{NEWER}"}}',
        history=(OLDER, MERGE, NEWER),
    ):
        self.state, self.base, self.builds, self.deploys = state, base, builds, deploys
        self.body, self.history = body, history

    def pull_request(self, number):
        return PullRequest(
            number, self.state, MERGE if self.state == "MERGED" else None, self.base, "main"
        )

    def runs(self, workflow, sha=None):
        if sha:
            return [Run(c, sha) for c in self.builds]
        return [Run(c, head) for c, head in self.deploys]

    def contains(self, ancestor, descendant):
        found = [c for c in self.history if c.startswith(descendant)]
        if not found or ancestor not in self.history:
            return None
        return self.history.index(ancestor) <= self.history.index(found[0])

    def fetch(self, url):
        if self.body is None:
            raise OSError("connection refused")
        return self.body


def run(**world):
    checks = check(2, URL, "build.yml", "deploy.yml", FakeProbe(**world))
    return {c.name: c for c in checks}, exit_code(checks)


# --- the shipped case -------------------------------------------------------------------


def test_a_pull_request_that_truly_shipped():
    steps, code = run()
    assert [c.ok for c in steps.values()] == [True, True, True, True]
    assert code == 0


# --- the failures that happened ---------------------------------------------------------


def test_green_pull_request_left_open_fails_merged():
    steps, code = run(state="OPEN")
    assert steps[MERGED].ok is False
    assert code == 1


def test_cancelled_build_is_caught_behind_a_green_deploy():
    """The next merge cancels this build. The later deploy is green and the service reports
    a commit that contains this one, so only `built` can tell that it was never built."""
    steps, code = run(builds=("cancelled",))
    assert steps[BUILT].ok is False
    assert "cancelled" in steps[BUILT].evidence
    assert steps[DEPLOYED].ok is True and steps[LIVE].ok is True
    assert code == 1


def test_a_cancelled_run_beside_a_successful_one_is_fine():
    assert run(builds=("cancelled", "success"))[1] == 0


def test_a_failed_build_fails():
    steps, code = run(builds=("failure",))
    assert steps[BUILT].ok is False
    assert code == 1


def test_merged_but_the_service_is_on_an_older_commit():
    steps, code = run(body=OLDER)
    assert steps[LIVE].ok is False
    assert code == 1


def test_merged_and_built_but_the_last_deploy_is_older():
    steps, code = run(deploys=(("success", OLDER),))
    assert steps[DEPLOYED].ok is False
    assert code == 1


def test_a_failed_deploy_does_not_count():
    steps, _ = run(deploys=(("failure", NEWER), ("success", OLDER)))
    assert steps[DEPLOYED].ok is False


def test_merged_into_another_branch_is_not_in_main():
    steps, code = run(base="release")
    assert steps[MERGED].ok is False
    assert code == 1


# --- unknown is not failure -------------------------------------------------------------


def test_nothing_is_checked_past_a_pull_request_that_is_not_merged():
    steps, _ = run(state="OPEN")
    assert [steps[n].ok for n in (BUILT, DEPLOYED, LIVE)] == [None, None, None]


def test_no_build_run_found_is_unknown():
    steps, code = run(builds=())
    assert steps[BUILT].ok is None
    assert code == 2


def test_a_build_still_running_is_not_cancelled():
    """GitHub reports no conclusion while a run is in flight."""
    steps, code = run(builds=("",))
    assert steps[BUILT].ok is None
    assert code == 2


def test_a_deploy_still_running_is_not_a_missing_deploy():
    steps, code = run(deploys=(("", NEWER), ("success", OLDER)))
    assert steps[DEPLOYED].ok is None
    assert code == 2


def test_no_deploy_run_found_is_unknown():
    assert run(deploys=())[0][DEPLOYED].ok is None


def test_a_service_that_does_not_answer_is_unknown_not_behind():
    steps, code = run(body=None)
    assert steps[LIVE].ok is None
    assert "connection refused" in steps[LIVE].evidence
    assert code == 2


def test_a_reported_commit_github_does_not_know_is_unknown_not_behind():
    steps, code = run(body="sha-0000000")
    assert steps[LIVE].ok is None
    assert code == 2


def test_a_failure_outranks_an_unknown():
    assert run(builds=("",), body=OLDER)[1] == 1


# --- reading the service's answer -------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        NEWER,
        NEWER[:7] + "\n",
        f"web:sha-{NEWER[:7]}",
        f'{{"version": "1.4.2", "commit": "{NEWER}"}}',
        # A date and a request id look like hashes too. GitHub does not know them, so they
        # are passed over.
        f'{{"built": "20261225", "request": "550e8400-e29b", "commit": "{NEWER[:12]}"}}',
    ],
)
def test_the_commit_is_found_in_the_answer(body):
    assert run(body=body)[0][LIVE].ok is True


def test_an_answer_with_no_commit_is_unknown():
    assert run(body="<html>ok</html>")[0][LIVE].ok is None


def test_a_passing_step_says_why_it_passes():
    """A later deploy carries an earlier commit, so the hashes differ. A bare hash that is
    not the merge commit reads as a failure to anyone comparing the two for equality."""
    steps, _ = run()
    for name in (DEPLOYED, LIVE):
        assert "contains" in steps[name].evidence
        assert MERGE[:7] in steps[name].evidence
        assert NEWER[:7] in steps[name].evidence
