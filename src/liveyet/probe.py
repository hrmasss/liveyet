"""The real Probe: GitHub's API and one GET to the running service. Read-only.

Standard library only. A 404 from GitHub means "no such thing" and becomes None or an empty
list. Any other failure (bad token, rate limit, no network) is raised as OSError and ends
the run, because a guess is worse than no answer.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from urllib.parse import urlencode

from liveyet.checks import PullRequest, Run

API = "https://api.github.com"

# The REST calls below were checked against this version on 2026-12-25.
# https://docs.github.com/en/rest/about-the-rest-api/api-versions
API_VERSION = "2026-03-10"

# The pull request is read through GraphQL because REST version 2026-03-10 removed
# `merge_commit_sha` from pull requests and names no replacement.
# https://docs.github.com/en/rest/about-the-rest-api/breaking-changes?apiVersion=2026-03-10
# https://docs.github.com/en/graphql/reference/objects#pullrequest
PR_QUERY = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    defaultBranchRef { name }
    pullRequest(number: $number) { state baseRefName mergeCommit { oid } }
  }
}
"""


class HttpProbe:
    def __init__(self, repo: str, token: str, timeout: int = 20) -> None:
        self.repo = repo
        self.token = token
        self.timeout = timeout

    def _github(self, path: str, body: dict | None = None) -> dict | None:
        request = urllib.request.Request(
            API + path,
            data=json.dumps(body).encode() if body else None,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": API_VERSION,
                "User-Agent": "liveyet",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as reply:
                return json.load(reply)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise

    def pull_request(self, number: int) -> PullRequest | None:
        owner, _, name = self.repo.partition("/")
        variables = {"owner": owner, "name": name, "number": number}
        reply = self._github("/graphql", {"query": PR_QUERY, "variables": variables}) or {}
        # GraphQL answers 200 with `data.repository` or `pullRequest` null when either is
        # missing, so every level can be None.
        repo = (reply.get("data") or {}).get("repository") or {}
        pr = repo.get("pullRequest")
        if not pr:
            return None
        return PullRequest(
            number=number,
            state=pr["state"],
            merge_commit=(pr.get("mergeCommit") or {}).get("oid"),
            base=pr["baseRefName"],
            default_branch=(repo.get("defaultBranchRef") or {}).get("name", ""),
        )

    def runs(self, workflow: str, sha: str | None = None) -> list[Run]:
        # https://docs.github.com/en/rest/actions/workflow-runs#list-workflow-runs-for-a-workflow
        query = {"per_page": 20} | ({"head_sha": sha} if sha else {})
        path = f"/repos/{self.repo}/actions/workflows/{workflow}/runs?{urlencode(query)}"
        rows = (self._github(path) or {}).get("workflow_runs", [])
        # Newest first, by when the run last started. A deploy that was run again is the
        # newest deploy, whatever its place in the list.
        rows.sort(key=lambda row: row["run_started_at"], reverse=True)
        return [Run(conclusion=row["conclusion"] or "", head_sha=row["head_sha"]) for row in rows]

    def contains(self, ancestor: str, descendant: str) -> bool | None:
        # https://docs.github.com/en/rest/commits/commits#compare-two-commits
        # `status` describes the second commit against the first: ahead, behind, identical
        # or diverged. The second contains the first when it is ahead or identical.
        reply = self._github(f"/repos/{self.repo}/compare/{ancestor}...{descendant}?per_page=1")
        if reply is None:
            return None
        return reply["status"] in ("ahead", "identical")

    def fetch(self, url: str) -> str:
        request = urllib.request.Request(url, headers={"User-Agent": "liveyet"})
        with urllib.request.urlopen(request, timeout=self.timeout) as reply:
            return reply.read(65536).decode("utf-8", "replace")
