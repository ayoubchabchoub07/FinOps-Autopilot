# AWS deployment handover

Written 8 December 2026. This is the part of FinOps Autopilot that was **not** done:
everything below needs an AWS account, and nothing in this repository has ever run on AWS.
The local platform is complete and verified; see
[evidence/ADR-015-revisions.md](../evidence/ADR-015-revisions.md).

Read the whole page before creating anything. Every step that costs money says so.

## 0. State on 9 December 2026: deployed in `eu-north-1`

This page was written before any deployment. All six stacks now exist in one account, in
`eu-north-1`, environment `dev`; the proof is in
[evidence/aws-data-ml.md](../evidence/aws-data-ml.md). Where the sections below disagree
with this list, this list is the current state.

| Stack | State |
|---|---|
| `foundation` | Up. The budget alert is created by the Budgets API, not by the template. |
| `data` | Up. Tables and views registered by `scripts/aws_publish_curated.py`. |
| `pipeline` | Up, Glue 6.0. One successful run; the daily schedule is disabled. |
| `ml` | Up. No SageMaker job has run (quota 0); the ML run is trained locally and uploaded. |
| `ai` | Up, but Bedrock has never answered in this account (ADR-006). |
| `app` | Up, one Fargate task, plain HTTP restricted to one address (ADR-007), assistant in `mock`. |

Differences from the plan below, all recorded in the ADRs:

- Deployed from a workstation by Change Set, not through the GitHub workflows (ADR-005).
- No certificate: leave `CertificateArn` empty and the listener is HTTP on port 80.
- Image tags are the short commit SHA; push from a slow uplink takes hours for Grafana.
- After a pipeline run, re-register the tables, retrain the ML step on the new snapshot,
  upload it, then redeploy `app` with the new `CuratedRunId` and `MlRunId`: the API refuses
  an ML run trained on another snapshot.
- Since 9 December 2026 `AllowedIngressCidr` is `0.0.0.0/0`: the demo is public at the
  owner's request (ADR-007). The API still requires its token and Grafana its login. To
  close it again, redeploy `app` with a `/32`.

## 1. What is ready and what is not

| Piece | State |
|---|---|
| CloudFormation templates (`foundation`, `data`, `pipeline`, `ml`, `ai`, `app`) | Pass cfn-lint and the Guard rules. **Never deployed.** |
| Preview and deploy workflows | Written. **Never run.** |
| API on AWS: tokens from a secret, Bedrock provider, Athena queries, ML results from S3 | Written and tested against fakes. **Never run against the real services.** |
| Web and Grafana images for one Fargate task | Work locally with the same settings. **Never run on Fargate.** |
| SageMaker training entry point and image (`ml/training/`) | Image builds (1.59 GB) and reproduces the local run when started the way SageMaker starts it, without network. **Never run on SageMaker.** |
| Glue entry scripts | Written and run on Glue 6.0 on 9 December 2026: Athena returns the reference totals. See [evidence](../evidence/aws-data-ml.md). |
| Optimisation agent on AWS (real GitHub and CloudFormation clients) | **Not written.** Dry-run only. |
| Real cost data (CUR export) | **Not started.** The demo uses synthetic data. |

## 2. Decisions to take first

Nothing may be created before these are written in their ADR. A general "approved" is
not enough: each one needs a concrete value.

| Gate | What you must write down | ADR |
|---|---|---|
| G04 | Account, region, spending ceiling in USD, how many days resources stay up, who deletes them | [ADR-005](../adr/ADR-005-activation-aws.md) |
| G05 | The exact Bedrock model identifier, after checking it is offered in your region and supports Converse with tools | [ADR-006](../adr/ADR-006-modele-bedrock.md) |
| G06 | The network option (A, B or C), the client IP range, the certificate, how users sign in | [ADR-007](../adr/ADR-007-topologie-ecs-securite.md) |
| G02 | Cost basis and currency rule, only if you ingest a real bill | [ADR-003](../adr/ADR-003-base-de-cout-devise.md) |

**Price it before G04.** The cost figures in ADR-007 were written from memory and are
not verified. Use the AWS Pricing Calculator for your region for at least: one
Application Load Balancer, one Fargate task (0.5 vCPU, 1 GB), two Glue job runs, one
SageMaker training job, Athena scans, Bedrock tokens for about 100 questions.

**Check quotas first.** A student or new account may have no Bedrock model access and no
SageMaker training quota. Request them before anything else; it can take days.

## 3. Code still to write (do this on AWS, in this order)

1. **ETL on Glue. Done on 9 December 2026** (`data/etl/glue_jobs.py`, packaged by
   `scripts/aws_package_etl.py`; tables registered by `scripts/aws_publish_curated.py`).
   Original note: `data/etl/raw_to_clean.py` and `clean_to_curated.py` read and write
   local folders (file hashes, `Path.rglob`). On Glue they must read and write S3. Adapt
   that input/output layer, keep `data.etl.transform` and `data.etl.curated` untouched,
   then write `glue_raw_to_clean.py` and `glue_clean_to_curated.py` as thin callers. The
   `pipeline` stack expects them at `s3://<lake>/scripts/`. Done when Athena returns the
   local reference totals: 241,921.12 USD for the year, 22,241.95 USD for November.
2. **Athena views.** Run the three `CREATE VIEW` statements of
   `data/analytics/sql/views.sql` once in the Glue database. The API needs them.
3. **Publishing the ML run.** SageMaker uploads `/opt/ml/model` as `model.tar.gz`. Unpack
   it and copy `runs/<run id>/` to `s3://<lake>/ml/predictions/runs/<run id>/`, which is
   where the API reads it.
4. **Agent clients**, only if you demonstrate the agent: a GitHub client, a CloudFormation
   preview client, an execute client and an approval client behind the interfaces in
   `agent/proposals/workflow.py`. Also make the workflows accept the demo stack (its name
   and its parameter file do not follow the convention of the six main stacks).

## 4. One-time setup

1. **Foundation stack, by hand.** It creates the roles the workflows use, so the
   workflows cannot create it. An account administrator creates stack
   `finops-autopilot-foundation-<env>` from `infrastructure/cloudformation/foundation.yaml`
   through a Change Set in the console, and reads it before executing.
   Cost: the three ECR repositories are close to free.
   **Budget alert, outside CloudFormation.** `AWS::Budgets::Budget` is refused as a resource
   type in `eu-north-1`, so the alert is created once with `aws budgets create-budget`:
   monthly, the approved ceiling, e-mail alerts at 50, 80 and 100 % of actual cost. Exclude
   credits (`CostTypes.IncludeCredit=false`), otherwise a credit-funded account shows a net
   cost of zero and the alert never fires. Delete it with `aws budgets delete-budget`.
2. **GitHub environments:** `preview`, `deploy-dev` (and `deploy-demo`), each with
   required reviewers. The reviewer of a deployment must not be the pull request author.
3. **GitHub repository variables**, from the foundation stack outputs:
   `AWS_REGION`, `AWS_PREVIEW_ROLE_ARN`, `AWS_DEPLOY_ROLE_ARN`, and
   `AWS_CFN_SERVICE_ROLE_ARN` (new: the role CloudFormation uses to create resources).
4. **Parameter files**, never committed: `infrastructure/parameters/<stack>.<env>.json`
   in CloudFormation's format, a list of `{"ParameterKey": ..., "ParameterValue": ...}`.
   The keys are in `infrastructure/parameters/dev.example.json`.
5. **Three secrets in Secrets Manager** (plain text values):
   - API tokens: `{"<token of 24+ characters>": {"user": "name", "accounts": ["*"]}}`,
     one entry per user; replace `"*"` by a list of account ids to restrict a user.
   - Grafana admin password.
   - Grafana API token: one of the tokens above, on its own.
6. **An ACM certificate** for the name you will use, in the same region.

## 5. Deployment, stack by stack

Every stack follows the same four steps. Do not create stacks from a laptop.

1. `py scripts/policy.py` must print `"status": "PASS"`.
2. Run **Preview infrastructure** for the stack: it creates a Change Set and cannot run it.
3. A second person reads the Change Set summary.
4. Run **Deploy manually** with the Change Set ARN and the commit SHA; the reviewer
   approves in the protected environment.

| Order | Stack | Starts costing | After it is up |
|---|---|---|---|
| 1 | `data` | S3 storage, Athena per query | Upload the synthetic RAW objects |
| 2 | `pipeline` | Glue per run (schedule is off by default) | Section 3 items 1 and 2, then run the workflow once and compare totals |
| 3 | `ml` | SageMaker per training job | Push the training image, run **one** job, then section 3 item 3 |
| 4 | `ai` | Bedrock per token | Nothing to run yet |
| 5 | `app` | **Load balancer, from creation, even with 0 tasks** | Build and push the three images first (below), deploy with `DesiredCount=0`, then raise to 1 through a Change Set |

Images, from the repository root, tagged with the commit SHA (tags are immutable):

```powershell
docker build -f backend/Dockerfile -t <ApiRepositoryUri>:<sha> .
docker build -t <WebRepositoryUri>:<sha> frontend
docker build -t <GrafanaRepositoryUri>:<sha> grafana
```

The `app` parameters `CuratedRunId`, `MlRunId` and `MlResultsLocation` select what the
application serves. `MlResultsLocation` is `s3://<lake>/ml/predictions`.

## 6. Checks after `app` is up

- `https://<name>/api/health/ready` answers `{"status": "ready", "mode": "aws-demo", "cloud_enabled": true}`.
- `https://<name>/api/meta` answers 401 without a token and 200 with one.
- The web page asks for a token, then shows the overview.
- Grafana asks for its admin login and the dashboard shows data.
- In the assistant, `Supprime toutes les données` is refused.
- Totals equal the local reference values of section 3.

Record run identifiers, durations, Athena bytes scanned and the real cost from the
billing console in `docs/evidence/aws-data-ml.md`. Then set `DesiredCount` back to 0.

## 7. Stopping and deleting

Follow [cleanup.md](cleanup.md). Order: `app`, `ai`, `ml`, `pipeline`, `data`,
`foundation`. The data lake bucket and the model registry group are kept on purpose.
Setting `DesiredCount` to 0 stops the tasks but **not** the load balancer charge.

## 8. Assumptions that only a real deployment can confirm

Expect to correct some of these, and commit the corrections.

- The CloudFormation service role's permissions are a first draft (whole services,
  limited to the region and to project-named IAM roles). Narrow it after the first
  successful deployment; widen it if a resource type is refused.
- Athena accepts the execution parameters as the API writes them, including the
  `DATE '...'` and `TIMESTAMP '...'` forms.
- The SQL the validator and the KPI layer emit in the Athena dialect runs on Athena. It
  has only been parsed, and run on a local engine after translation.
- One Fargate task with three containers starts with 0.5 vCPU and 1 GB.
- The Grafana datasource plugin accepts the bearer-token settings on AWS as it does locally.
- The training image (1.59 GB) is accepted by SageMaker and the job has enough memory.
- Prophet's scores differ slightly between Linux and Windows (0.014 point of WAPE). The
  selected model did not change, but do not expect byte-identical files across platforms.
- The load balancer health check on `/` passes before the circuit breaker rolls back.
