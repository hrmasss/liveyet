# liveyet

Is this pull request really running in production?

A green pull request is not a shipped change. liveyet walks the four steps in between and
prints one line for each.

| Step | Passes when | Catches |
|---|---|---|
| merged | the pull request is merged into the default branch | a green pull request that was never merged |
| built | a build ran on the merge commit itself and succeeded | a build cancelled by the next merge |
| deploy recorded | the last successful deploy shipped a commit that contains it | a merge that nothing has deployed |
| live | the running service reports a commit that contains it | a service still on an old commit |

Each step reads GitHub or the running service. None of them reads a report somebody wrote.

## Why four steps and not one

The last step looks like it would be enough. It is not, because of one case.

A merge lands and its build starts. A second merge lands and cancels that build. A deploy
goes green afterwards. The service reports the newer commit, and the newer commit contains
the first one. Steps one, three and four all pass. But no build ever ran on the first merge
commit.

Whether that matters depends on the pipeline. If every build makes a whole image from the
newest commit, the later build covers the earlier one. If the deploy tags forward whatever
image was built last, production runs old code under a new tag and nothing says so. That
happened in the project this tool comes from.

Only the second step sees it. It asks about that commit's own build, not the latest one.

## Real runs

These ran against this repository's own pull requests on 2026-12-25. The full output is in
`evidence/runs.txt`.

Pull request 1 shipped:

```
$ liveyet 1 http://127.0.0.1:41100/version --repo hrmasss/liveyet
merged          pass  #1 merged into main as 6e18925
built           pass  build.yml succeeded on 6e18925
deploy recorded pass  deploy.yml deployed 7b24b90, which contains 6e18925
live            pass  service reports 7b24b90, which contains 6e18925
exit code 0
```

Pull request 2 was merged a moment before pull request 3, and that merge cancelled its
build. The deploy after it was green:

```
$ liveyet 2 http://127.0.0.1:41100/version --repo hrmasss/liveyet
merged          pass  #2 merged into main as 9a2e7e9
built           FAIL  build.yml on 9a2e7e9 was cancelled, no successful build
deploy recorded pass  deploy.yml deployed 7b24b90, which contains 9a2e7e9
live            pass  service reports 7b24b90, which contains 9a2e7e9
exit code 1
```

To repeat them, with `uv` and a logged-in `gh`:

```sh
./evidence/repeat.sh
```

What these runs do not show: the pull requests, builds and deploy runs are real, but the
deploy workflow here is a stand-in that ships nothing, and the service is a local web
server that answers with the commit of the last deploy run. liveyet has not been run
against a hosted service. This repository's build makes everything from the newest commit,
so the cancelled build in the second run did no harm here. The run shows that it is caught.

## Use

It needs Python 3.12 or newer and [uv](https://docs.astral.sh/uv/). It is not on PyPI.

```sh
git clone https://github.com/hrmasss/liveyet
cd liveyet
uv sync
export GITHUB_TOKEN=$(gh auth token)
uv run liveyet 123 https://app.example/version --repo you/app
```

The two arguments are a pull request number and an address on your service.

| Option | Default | Meaning |
|---|---|---|
| `--repo` | `$GITHUB_REPOSITORY` | the repository, as `owner/name` |
| `--build` | `build.yml` | file name of the workflow that builds |
| `--deploy` | `deploy.yml` | file name of the workflow that deploys |

GitHub Actions sets `GITHUB_REPOSITORY` for you
([source](https://docs.github.com/en/actions/reference/workflows-and-actions/variables)).
The token is read from `GITHUB_TOKEN`, then `GH_TOKEN`. It must be able to read the
repository's pull requests and Actions runs.

### What the service has to do

Answer one GET with the commit it runs. Plain text and JSON both work:

```
7b24b90
```

```json
{"version": "1.4.2", "commit": "7b24b9050dc5290935db2ce7a82d5261461e8682"}
```

liveyet looks for things in the answer that look like a commit hash, 7 to 40 hex
characters. It asks GitHub about the first five and uses the first one that is a commit in
the repository. So a date or a request id in the answer does no harm.

### Exit code

| Code | Meaning |
|---|---|
| 0 | all four steps pass |
| 1 | at least one step failed |
| 2 | no step failed, but at least one could not be decided |

A step that cannot be decided prints `?`. A build that is still running has not failed. A
service that does not answer has not been shown to run old code. Bad arguments, a missing
token and a GitHub error also exit with 2.

The exit code is the point. Put the command last in a CI job, or make it the last thing a
coding agent must pass before it says the work is done.

## Limits

- GitHub only. The build and the deploy must each be a GitHub Actions workflow.
- A token is always needed, on public repositories too. The pull request is read through
  GitHub's GraphQL API, and that API takes no anonymous calls
  ([source](https://docs.github.com/en/graphql/guides/forming-calls-with-graphql#authenticating-with-graphql)).
- `built` wants a successful run on the merge commit itself. If your pipeline builds
  everything from the newest commit, a later build covers an earlier cancelled one, and
  this step is stricter than you need.
- `deploy recorded` shows that the deploy workflow went green on a commit. That is what
  the deployer said, not what runs. Only `live` asks the service.
- `live` trusts what the service says about itself. A service that reads its commit from a
  setting written at deploy time can report a new commit on an old image.
- It reads the last 20 runs of each workflow and no further back.
- One pull request and one address per call.
- It talks to `api.github.com`. GitHub Enterprise Server is not supported.

I wrote this for my own use. I do not know of anyone else who needs it.

## What already exists

- GitHub's [Deployments API](https://docs.github.com/en/rest/deployments/deployments)
  records what the deployer reported. It does not ask the service what it runs.
- [Kosli](https://www.kosli.com) is a commercial product and has to be wired into the
  pipeline.
- [Argo CD](https://argo-cd.readthedocs.io) and [Flux](https://fluxcd.io) compare what
  runs with what git says, for Kubernetes only.
- [whatsdeployed](https://github.com/peterbe/whatsdeployed) is a web app that shows which
  commits are on which environment.

I found nothing that walks all four steps, or that flags a cancelled build behind a later
green deploy. That is the one thing this tool adds.

## Where it comes from

The checks and their tests are lifted from the ship check in
[Fleet](https://github.com/hrmasss/fleet), a dispatch queue for coding agent sessions.
Fleet's version also reads session files and containers over SSH. Those parts are left out
here on purpose.

## Working on it

```sh
uv sync
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
```

| File | What is in it |
|---|---|
| `src/liveyet/checks.py` | the four steps and the exit code, no network |
| `src/liveyet/probe.py` | the calls to GitHub and the one GET to the service |
| `src/liveyet/cli.py` | arguments in, four lines out |
| `tests/test_checks.py` | the steps against a fake world |
| `tests/test_probe.py` | how GitHub's answers are read |

## Licence

MIT. See `LICENSE`.
