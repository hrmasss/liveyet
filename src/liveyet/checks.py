"""The four steps between "the pull request is green" and "production runs it".

    merged           the pull request is in the default branch
    built            the merge commit's own build passed
    deploy recorded  the last successful deploy shipped a commit that contains it
    live             the running service reports a commit that contains it

Each step reads the world, never somebody's report of it. Everything outside this file is
reached through `Probe`, so the logic can be tested without a network.

A step can be unknown (`ok is None`). Unknown is not failure. A build that is still going
has not failed, and a service that does not answer has not been shown to run old code.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Protocol

MERGED, BUILT, DEPLOYED, LIVE = "merged", "built", "deploy recorded", "live"

# What a commit hash looks like in a service's answer: "010e055", "sha-010e055", or the
# full 40 characters. Other things look like this too (a date, a request id), so `live`
# asks GitHub about each candidate and uses the first one that is a commit.
HASH = re.compile(r"\b[0-9a-f]{7,40}\b")
CANDIDATES = 5


@dataclass(frozen=True, slots=True)
class PullRequest:
    number: int
    state: str  # OPEN, CLOSED or MERGED
    merge_commit: str | None
    base: str  # the branch it targets
    default_branch: str


@dataclass(frozen=True, slots=True)
class Run:
    conclusion: str  # "success", "cancelled", "failure", ... or "" while it is still going
    head_sha: str = ""


@dataclass(frozen=True, slots=True)
class Check:
    name: str
    ok: bool | None
    evidence: str

    @property
    def mark(self) -> str:
        return {True: "pass", False: "FAIL", None: "?"}[self.ok]


class Probe(Protocol):
    """Every outward call. `probe.HttpProbe` is the real one, the tests pass a fake."""

    def pull_request(self, number: int) -> PullRequest | None: ...

    def runs(self, workflow: str, sha: str | None = None) -> list[Run]:
        """Runs of one workflow, newest first. With `sha`, only runs on that commit."""

    def contains(self, ancestor: str, descendant: str) -> bool | None:
        """Is `ancestor` in the history of `descendant`? None when GitHub knows neither."""

    def fetch(self, url: str) -> str:
        """The body of one GET. Raises OSError when there is no answer."""


def merged(number: int, probe: Probe) -> tuple[Check, str | None]:
    """Returns the check and, only when it passes, the merge commit the other steps follow."""
    pr = probe.pull_request(number)
    if pr is None:
        return Check(MERGED, None, f"#{number} not found"), None
    if pr.state != "MERGED":
        return Check(MERGED, False, f"#{number} is {pr.state.lower()}, not merged"), None
    if not pr.merge_commit:
        return Check(MERGED, None, f"#{number} is merged but GitHub gives no merge commit"), None
    if pr.base != pr.default_branch:
        # A pull request merged into another branch is not in the default branch yet. The
        # pull request that carries that branch forward is the one to check.
        return Check(
            MERGED, False, f"#{number} merged into {pr.base}, not {pr.default_branch}"
        ), None
    sha = pr.merge_commit
    return Check(MERGED, True, f"#{number} merged into {pr.base} as {sha[:7]}"), sha


def built(sha: str | None, workflow: str, probe: Probe) -> Check:
    if not sha:
        return Check(BUILT, None, "not checked, no merge commit")
    outcomes = [r.conclusion for r in probe.runs(workflow, sha)]
    if not outcomes:
        return Check(BUILT, None, f"no run of {workflow} found for {sha[:7]}")
    if "success" in outcomes:
        return Check(BUILT, True, f"{workflow} succeeded on {sha[:7]}")
    if "" in outcomes:
        # In flight is not cancelled and is not failure. Ask again in a few minutes.
        return Check(BUILT, None, f"{workflow} still running on {sha[:7]}")
    if "cancelled" in outcomes:
        # The stale image trap. The next merge cancels this build, a later deploy goes
        # green anyway, and nothing reports that this commit was never built.
        return Check(BUILT, False, f"{workflow} on {sha[:7]} was cancelled, no successful build")
    return Check(BUILT, False, f"{workflow} on {sha[:7]}: {', '.join(outcomes)}")


def deployed(sha: str | None, workflow: str, probe: Probe) -> Check:
    if not sha:
        return Check(DEPLOYED, None, "not checked, no merge commit")
    runs = probe.runs(workflow)
    if not runs:
        return Check(DEPLOYED, None, f"no run of {workflow} found")
    done = [r for r in runs if r.conclusion == "success"]
    if done:
        last = done[0].head_sha
        inside = probe.contains(sha, last)
        if inside:
            # Say why this passes. A later deploy carries an earlier commit, so the two
            # hashes differ and look like a failure to anyone comparing them for equality.
            return Check(
                DEPLOYED, True, f"{workflow} deployed {last[:7]}, which contains {sha[:7]}"
            )
        if inside is None:
            return Check(DEPLOYED, None, f"cannot compare {sha[:7]} with deployed {last[:7]}")
    if not runs[0].conclusion:
        return Check(DEPLOYED, None, f"{workflow} is still running")
    if not done:
        return Check(DEPLOYED, False, f"no successful run of {workflow} in the last {len(runs)}")
    return Check(
        DEPLOYED, False, f"last successful {workflow} shipped {last[:7]}, without {sha[:7]}"
    )


def live(sha: str | None, url: str, probe: Probe) -> Check:
    if not sha:
        return Check(LIVE, None, "not checked, no merge commit")
    try:
        body = probe.fetch(url)
    except OSError as e:
        return Check(LIVE, None, f"no answer from {url}: {e}")
    for said in HASH.findall(body)[:CANDIDATES]:
        inside = probe.contains(sha, said)
        if inside is None:
            continue  # not a commit in this repo, try the next candidate
        if inside:
            return Check(LIVE, True, f"service reports {said[:7]}, which contains {sha[:7]}")
        return Check(LIVE, False, f"service reports {said[:7]}, without {sha[:7]}")
    return Check(LIVE, None, f"no commit of this repo in the answer from {url}")


def check(number: int, url: str, build: str, deploy: str, probe: Probe) -> tuple[Check, ...]:
    first, sha = merged(number, probe)
    return (first, built(sha, build, probe), deployed(sha, deploy, probe), live(sha, url, probe))


def exit_code(checks: tuple[Check, ...]) -> int:
    """0 when all four pass, 1 when a step failed, 2 when none failed but one is unknown."""
    if any(c.ok is False for c in checks):
        return 1
    if any(c.ok is None for c in checks):
        return 2
    return 0
