# How to finish FinOps Autopilot

Written 8 December 2026, right after B06–B16 were merged into `main`.

**Where the project stands:** the whole platform runs on a laptop with synthetic data.
Nothing has ever run on AWS. Finishing the project means doing the AWS part (batches
B11–B13), then closing the items that are marked PARTIAL.

This guide is ordered. Part 1 is for tomorrow's submission. Parts 2 to 6 are the
remaining work, in the order it has to happen.

---

## Part 1 — Before the submission (about 1 hour)

Nothing here needs AWS.

### 1.1 Confirm CI is green on `main`

On 8 December 2026 all four CI runs succeeded: the two pull requests (#1 for B05, #2 for
B06–B16) and the two resulting pushes to `main`. Check it is still the case:

```powershell
gh run list --repo ayoubchabchoub07/FinOps-Autopilot --limit 5
```

If a later run fails, open it with `gh run view <id> --log-failed` and see
[Troubleshooting](#troubleshooting-ci).

**Small task left:** B01 was PARTIAL only because CI had never been observed on a real
pull request. It now has been (runs 48144829756 and 48144840891). Change the B01 row to
PASS in `FINOPS_IMPLEMENTATION_PLAN.md` §16 and in `README.md`, and add one line with
the run links to `docs/evidence/B01.md`.

### 1.2 Run the demo once from start to finish

```powershell
cd C:\Users\Tarek\FinOps-Autopilot
git switch main; git pull
py scripts/tasks.py setup
py scripts/pipeline.py --skip-spark    # snapshots already exist on this machine
py scripts/tasks.py dev
py scripts/acceptance.py               # must end with "status": "PASS"
```

Start Docker Desktop first. On a machine that has never run the project, drop
`--skip-spark`; the first run downloads about 455 MB and can take 30 minutes or more on
a slow connection.

### 1.3 Look at the four pages nobody has looked at yet

Only the overview and forecast pages were checked by eye. Open each of these at
<http://127.0.0.1:18000/> and confirm it is readable, in both light and dark mode:

- [ ] Cost explorer: change the dates and the service filter; the total must change.
- [ ] Anomalies: the table shows events; the evaluation table shows two detectors.
- [ ] Resources and optimisation: 7 recommendations, total 36.50 USD.
- [ ] Assistant: click the four example questions, then type `Supprime toutes les données`
      and confirm it is refused.
- [ ] Grafana (link in the menu): log in with user `finops-local` and the password in
      `.local/secrets/grafana-admin-password`; the dashboard shows 8 panels with data.

If a page looks wrong, fix it before the defence or remove it from the walkthrough.

### 1.4 Rehearse

Follow [demo/defense-script.md](demo/defense-script.md) with a timer. Read its
"questions probables" section: the honest answers about AWS, the baseline model and the
mock assistant are the ones the jury is most likely to probe.

### 1.5 Have the team review two things

- [x] [ADR-015](adr/ADR-015-decisions-locales-b06-b15.md): revision 2 ACCEPTED on
      8 December 2026. Revision 3 (code fixes made afterwards) has not been reviewed yet;
      see [evidence](evidence/ADR-015-revisions.md).
- [ ] [evidence/local-acceptance.md](evidence/local-acceptance.md): the plan requires
      this note to be reviewed and signed before any AWS step.

---

## Part 2 — Decisions only people can take

The plan forbids any AWS action until these are written down. Each one lives in an ADR
that is still PROPOSED. Fill in the ADR, set the status to APPROVED, name the approver
and the date.

| Gate | Decide | ADR | Blocks |
|---|---|---|---|
| G04 | AWS account, region, spending ceiling, how long resources stay up, who cleans up | [ADR-005](adr/ADR-005-activation-aws.md) | everything in Part 3 onwards |
| G02 | Cost basis for real data (unblended or amortised) and currency rule | [ADR-003](adr/ADR-003-base-de-cout-devise.md) | ingesting real CUR data |
| G05 | Which Bedrock model, after checking it is available in the region and supports Converse with tools | [ADR-006](adr/ADR-006-modele-bedrock.md) | B12 assistant |
| G06 | HTTPS certificate, who may reach the app (IP range), how users log in | [ADR-007](adr/ADR-007-topologie-ecs-securite.md) | B12 application |
| G07 | Where real budgets come from | [ADR-008](adr/ADR-008-budgets-finops.md) | real budget figures |
| G08 | Which stack the agent may touch, who may approve | [ADR-009](adr/ADR-009-perimetre-gitops.md) | B15 on AWS |
| G01 | Whether any public dataset is acceptable for external validation | [ADR-002](adr/ADR-002-datasets-publics.md) | external ML validation |

**Cost warning for G04.** No cost estimate exists yet: the docs list *what* costs money,
not *how much*. Before approving, price at least these in the chosen region with the AWS
Pricing Calculator: one Application Load Balancer left running, two Glue jobs, one
SageMaker training job, Bedrock tokens for about 100 questions. A student or free-tier
account may not have Bedrock or SageMaker quota at all; check that first.

---

## Part 3 — Code that is missing before AWS can work (B11 prerequisites)

**Update, 8 December 2026:** items 4, 6, 7, 8, 11 and 12 are now written and tested
locally (never on AWS). The up-to-date list and the deployment steps are in
[operations/aws-deployment.md](operations/aws-deployment.md); follow that page.

The CloudFormation templates reference these, but they do not exist yet. All of this can
be written and tested locally before spending anything.

| # | What to write | Where | How to know it is done |
|---|---|---|---|
| 1 | Glue entry script for RAW → CLEAN that reads S3 and calls `data.etl.transform.normalize` | `data/etl/glue_raw_to_clean.py` | Same output as the local job on the same input |
| 2 | Glue entry script for CLEAN → CURATED calling `data.etl.curated` | `data/etl/glue_clean_to_curated.py` | Reconciliation PASS, same totals as local |
| 3 | Packaging of the `data` package for Glue (`--extra-py-files` zip) | script under `scripts/` | Glue job imports succeed |
| 4 | Athena query backend for the API, next to the DuckDB one | `backend/app/services/store.py` | The 18 API tests pass against both backends |
| 5 | **Partly done:** the validator takes a `dialect` argument and its Athena output parses. Still to do: run it on Athena | `backend/app/assistant/sql_guard.py` | The 29 attack tests pass on Athena |
| 6 | SageMaker training container wrapping `ml.run` | `ml/training/` | Runs locally with `docker run` on a mounted snapshot |
| 7 | **Done:** API reads its tokens from `FINOPS_API_TOKENS_JSON` | `backend/app/core/config.py` | `test_tokens_can_come_from_an_injected_secret` |
| 8 | **Done:** Bedrock provider built for `FINOPS_MODE=aws-demo` with auth required | `backend/app/main.py` | `test_bedrock_is_wired_only_for_a_valid_hosted_configuration` |
| 11 | API reads ML results from S3 (today: local files) | `backend/app/services/store.py` | Forecast page works on AWS |
| 12 | CloudFormation service role, so the deploy role can create resources | `infrastructure/cloudformation/foundation.yaml` | First Change Set executes |
| 9 | Grafana Athena datasource provisioning | `grafana/provisioning/` | Dashboard loads on AWS |
| 10 | Real parameter files, kept out of Git | `infrastructure/parameters/<stack>.<env>.json` | `preview-infra` accepts them |

Rule from the plan that matters most here: **do not fork the transformations.** Items 1
and 2 must be thin wrappers around the existing shared functions, not copies.

Warning for items 1 and 2: `data/etl/raw_to_clean.py` and `clean_to_curated.py` read and
write local paths (file hashes, `Path.rglob`). On Glue they must read and write S3, so
their input/output layer has to be adapted first. This was not attempted offline.

Keep the same working method for each item: write the failing test, make it pass, run
`py scripts/tasks.py test`, record the result in `docs/evidence/`.

---

## Part 4 — The AWS batches, in order

Do not start until G04 is APPROVED. Follow
[operations/aws-runbook.md](operations/aws-runbook.md); it has never been executed, so
expect to correct it as you go and commit the corrections.

Every stack goes through the same four steps. No shortcut with `aws cloudformation
create-stack` from a laptop.

1. Run `py scripts/policy.py` locally: must be PASS.
2. Run the **Preview infrastructure** workflow: it creates a Change Set and cannot
   execute it.
3. A second person reads the Change Set summary.
4. Run the **Deploy manually** workflow with the Change Set ARN and commit SHA; the
   reviewer approves in the protected GitHub environment.

One-time GitHub setup before step 2: create the environments `preview`, `deploy-dev`
(and `deploy-demo`) with required reviewers, and set the repository variables
`AWS_REGION`, `AWS_PREVIEW_ROLE_ARN`, `AWS_DEPLOY_ROLE_ARN`. The two roles come from the
`foundation` stack, which therefore has to be created once by hand by an account admin,
through a reviewed Change Set in the console.

### B11 — Data lake, ETL, Athena, SageMaker

- [ ] Deploy `foundation`, then `data`, then `pipeline`.
- [ ] Upload the synthetic RAW objects to S3; run the Step Functions workflow once.
- [ ] In Athena, check the totals against the local reference: year 241,921.12 USD,
      November 22,241.95 USD.
- [ ] Run the workflow a second time: totals must not change.
- [ ] Make one Glue job fail on purpose: the workflow must end in `Failed`, nothing published.
- [ ] Deploy `ml`; run **one** training job; register the model; run batch inference;
      confirm 30 forecast dates per series.
- [ ] Record run IDs, durations, Athena bytes scanned in `docs/evidence/aws-data-ml.md`.
- [ ] Stop or delete what is not needed. Set `DesiredCount` and schedules back to off.

### B12 — Bedrock, Grafana, application on ECS

- [ ] Try 2 or 3 available Bedrock models on a few of the 21 canonical questions; record
      quality, latency and token cost; pick one and record it in ADR-006.
- [ ] Build and push the three images to ECR.
- [ ] Deploy `ai`, then `app` with `DesiredCount=0`; raise it to 1 through a Change Set.
- [ ] Walk the full user path: log in → dashboard → filter → forecast → chat.
- [ ] Send the attack questions again; confirm they are refused on AWS too.
- [ ] Set `DesiredCount` back to 0. Remember the load balancer still costs money.

### B13 — CI/CD and clean-up

- [ ] Open a pull request with a deliberately broken test: CI must block it.
- [ ] Try to run **Deploy manually** without approval: it must not run.
- [ ] Do one full deploy → smoke test → controlled stop, and keep the run links.
- [ ] Fill in [operations/cost-and-cleanup-checklist.md](operations/cost-and-cleanup-checklist.md)
      with the **real** cost from the billing console.
- [ ] Delete the stacks in the order given in [operations/cleanup.md](operations/cleanup.md).

---

## Part 5 — Close the PARTIAL batches

| Batch | What is missing | How to close it |
|---|---|---|
| B01 | CI seen on a real PR | Part 1.1 |
| B08 | Real Bedrock and Athena calls; Guardrails never evaluated | Done as part of B12; add a Guardrail and test one blocked prompt |
| B15 | Real GitHub and CloudFormation clients; real demo | Write the two clients behind the existing interfaces in `agent/proposals/workflow.py`; deploy `demo-optimizable`; run the one allowed change (`InstanceSize` large → medium) end to end; show one refusal |
| B15 | ~~Policy checks not re-run inside the proposal flow~~ | Done: `Workflow.propose` calls `agent/proposals/checks.py` before opening the PR |
| B15 | Approval record is a test double | Write an `ApprovalClient` that reads the reviewers of the protected GitHub environment |
| B16 | No AWS evidence; not tested from a clean clone on a second machine | After B13, redo the tables in `docs/evidence/B16.md`; have a teammate run Part 1.2 on their own laptop from a fresh clone |

---

## Part 6 — Known weak spots worth fixing

Ordered by how likely a reviewer is to notice.

1. **The selected model copies outliers.** The seasonal-naive baseline repeats last
   week's value, including a one-off credit. Try the median of the last 4 same weekdays;
   it must be compared on validation only, like the others.
2. **Anomaly evaluation is thin.** Only 10 injected spikes in the test set, all ×2.5.
   Generate a harder test set (smaller spikes, drifts) with a new seed and re-evaluate.
3. **No external validation.** If G01 approves a public dataset, run the same backtest
   on it; if not, keep saying NOT_AVAILABLE.
4. ~~Tool versions are not pinned.~~ Done on 8 December 2026: versions and SHA-256 pinned.
5. **Forecast chart has gaps.** The global line breaks on any day where one series has
   no cost. Consider plotting per-service lines instead.
6. **Assistant sessions are in memory** and the mock only understands keywords. Fine for
   the demo; say so if asked.
7. **No browser end-to-end test and no accessibility audit.** Add Playwright for the
   five pages if time allows.
8. **The inventory in CURATED has one resource.** The agent uses a separate
   hand-written file. A real inventory needs the boto3 adapter against a real account.

---

## Rules that still apply

These come from the implementation plan and are easy to break under time pressure:

- CloudFormation only. No Terraform.
- No AWS resource without an approved G04 and a cost review.
- Never present synthetic numbers as real. Keep the DEMO label everywhere.
- Never mark a batch PASS without a command and its observed result in `docs/evidence/`.
- Never add OpenCost allocation to the AWS bill total.
- The agent never executes anything without two separate human approvals.

---

## Troubleshooting CI

If the `main` run fails, these are the likely causes, most probable first:

| Symptom in the log | Cause | Fix |
|---|---|---|
| `uv sync` fails or complains about the lockfile | CI pins uv 0.12.2; the lock was written with uv 0.13.9 | Bump the version in `.github/workflows/ci.yml` to match |
| Prophet fails to install or import | New ML dependency group on a Linux runner | Read the error; pin `prophet` and `cmdstanpy` versions in `pyproject.toml` |
| Job cancelled around 25 minutes | Spark image + ML install + policy image exceed `timeout-minutes: 25` | Raise the timeout to 45 |
| `scripts/policy.py` fails on `docker run` | Bind mount or download of cfn-guard/OPA failed | Re-run once; if it repeats, pin the download URLs |
| `test_dry_run_cli_needs_no_aws_credentials` fails | The test clears `PATH`; behaviour differs on Linux | Pass `sys.executable` only and keep `PATH` |
| Frontend format check fails | Line endings | Run `npx prettier --write .` in `frontend/` and commit |

After any fix: branch, pull request, wait for green, then merge.

---

## Quick reference

| I want to… | Command |
|---|---|
| Install everything | `py scripts/tasks.py setup` |
| Rebuild all data | `py scripts/pipeline.py` |
| Start / stop the app | `py scripts/tasks.py dev` / `py scripts/tasks.py down` |
| Check the running app against the data | `py scripts/acceptance.py` |
| Run all host tests | `py scripts/tasks.py test` |
| Run Spark tests | `py scripts/etl.py test` |
| Check templates and policies | `py scripts/policy.py` |
| See what is real vs prepared | [architecture/final-state.md](architecture/final-state.md) |
| See status per batch | `FINOPS_IMPLEMENTATION_PLAN.md` §16 |
