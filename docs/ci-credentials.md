# CI AI Credential: Ownership and Rotation

This runbook covers the `LLAP_API_TOKEN` GitHub Actions secret. Two workflow files use it:

| File | Workflow name in Actions | Trigger (from the YAML) | Jobs |
|------|--------------------------|-------------------------|------|
| `issue-triage.yml` | `Issue Triage` | `issues: types: [opened]` | `Add to Project`, `AI Issue Triage` |
| `pr-review.yml` | `PR Code Review` | `pull_request: types: [opened, synchronize, reopened]`, `branches: [main]` | `Wait for CI`, `AI Code Review` |

`AI Code Review` is a job, not a workflow. Only `AI Issue Triage` and `AI Code Review` call LLAP.
 Every model call goes through LLAP (`https://llap.sy1.ovh.aperim.net`). See issue #159 and PR #237.

**Never write a secret value in an issue, PR, log, chat or file.** This page holds no secret values.

## Roles

Roles are not named people. Each role holder is the person who holds the role at the time.

| Role | Owns |
|------|------|
| Repository Actions secret administrator | Sets, replaces and deletes the `LLAP_API_TOKEN` Actions secret in Settings → Secrets and variables → Actions. |
| Authorized LLAP credential issuer | Issues the dedicated, rate-limited LLAP key for this repository's CI. Revokes the old key at LLAP. |

One person can hold both roles. The two steps below stay separate.

## Safe rotation

1. The issuer creates a new dedicated, rate-limited LLAP key for this repository's CI only.
2. The issuer passes the key to the administrator through an approved secret channel. Do not use chat, issues or logs.
3. The administrator replaces the `LLAP_API_TOKEN` Actions secret. Paste the value directly into the GitHub secret form.
4. Verify with a fresh event (see Verification below). The change time T is the moment of step 3.
5. After verification passes and the drain rule has passed, the issuer revokes the old key at LLAP.

If verification fails, keep the old key valid until you find the cause. Then follow the rollback steps below.

## Runs that can keep a key (drain rule)

GitHub reads a repository secret when a workflow run is queued, not when a job starts ([GitHub docs: Secrets reference](https://docs.github.com/en/actions/reference/security/secrets)). A run that was queued before a secret change can keep the old value, even if its job has not started yet. In `pr-review.yml` the `AI Code Review` job needs the `Wait for CI` job (up to 10 minutes), so a run can hold a key for a long time before it uses it. Neither `issue-triage.yml` nor `pr-review.yml` sets `timeout-minutes` or `concurrency`, so a job can run up to the GitHub default of 360 minutes.

Use this one rule before you revoke **either** key: the old key after a rotation, or the failed replacement key after a rollback.

1. Name the change time T: the moment when the administrator finished saving the secret change. If you are not sure when it was, use the latest time it could have been. Add a margin, not subtract one.
2. Open Actions. Filter for the `Issue Triage` and `PR Code Review` workflows (the `AI Code Review` job is in `PR Code Review`). List every run in the status `queued`, `waiting`, `pending` or `in progress`.
3. Any run that was created before T, or that you cannot place with certainty, can hold the key you want to revoke. Count queued runs that have not started. Count in-flight runs.
4. Let each of these runs finish. Do not cancel it. A cancelled run loses its result and can leave a PR or issue without its review or labels.
5. Revoke only when no such run remains. A run that was created after T read the current secret and does not block revocation. The rule is the same for both keys: after a rotation it protects the old key, and after a rollback it protects the failed replacement key.
6. If a run is stuck, do not rely on a re-run. A re-run keeps the original commit SHA and ref ([GitHub docs: Re-running workflows](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/re-run-workflows-and-jobs)). These docs do not say which secret value a re-run reads, so this runbook makes no assumption. Cancel a stuck run only when the issuer accepts that its result is lost. Then use a fresh event (see Verification).

Do not revoke a key while a run that can hold it exists. It would fail that run with an authentication error.

## Rollback

Use rollback when verification fails and the replacement key is the cause (for example, the new key is rejected, rate-limited too low, or wrongly scoped).

1. Do not revoke the old key. It must stay valid until verification passes. Keep it in approved custody (the issuer's approved secret store). Do not copy it to chat, issues, logs or files.
2. The issuer passes the old key to the administrator through the approved secret channel. If the old key was already revoked, the issuer issues a new dedicated key instead and starts safe rotation again.
3. The administrator restores the prior key: replace the `LLAP_API_TOKEN` Actions secret with it. Paste the value directly into the GitHub secret form. This is a new change time T.
4. Verify recovery with a fresh event (see Verification below). The `AI Issue Triage` job must pass and the expected labels must be applied.
5. Do not re-run a run that failed because of the failed key. Its secret semantics are not proven. Recover each affected issue or PR only when the result is still needed (see Recovery of affected items below).
6. Apply the drain rule above to the failed replacement key. Runs queued before the new T can hold it. Then the issuer revokes that key at LLAP. Find the cause before the next rotation.

If recovery verification also fails, stop. Keep both keys valid and escalate to the issuer to find the cause. Do not change the workflows.

Rotate on a suspected leak, on a change of role holder, and on the schedule that the issuer sets.

## Recovery of affected items

A run that failed with an authentication error leaves its issue or PR without a result. Recover it from a state after the last change time T.

### Issue without triage

`Issue Triage` runs only on `issues: opened`. An existing issue cannot produce another `opened` event. Do not open a duplicate issue and do not bypass any security control. Triage the original issue by hand. This needs triage rights on the repository and, for the project step, a token with the `project` scope.

```bash
REPO=troykelly/homeassistant-abcemergency
N=<issue number>
# 1. Check project membership (project 6, owner troykelly).
gh project item-list 6 --owner troykelly --limit 500 --format json \
  | jq --arg u "https://github.com/$REPO/issues/$N" '.items[] | select(.content.url == $u)'
# No output: the issue is not in the project. Add it.
gh project item-add 6 --owner troykelly --url "https://github.com/$REPO/issues/$N"
# 2. Read the issue and its labels.
gh issue view "$N" --repo "$REPO" --json title,body,labels
# 3. Apply the triage labels that fit (the `Issue Triage` prompt lists them:
#    `priority: ...`, `component: ...`, `needs-info`, `upstream`, `ha-core`, `version: ...`).
gh issue edit "$N" --repo "$REPO" --add-label "<label1>,<label2>"
gh issue edit "$N" --repo "$REPO" --remove-label "needs-triage"
# 4. Leave a record. Do not add `ai-triaged`: no AI triage ran.
gh issue comment "$N" --repo "$REPO" --body "Triaged by hand on <date> after the CI AI credential failure (#159). Labels applied: <labels>."
```

Use only labels that exist in `.github/labels.yml`. Do not write a secret value in the comment.

### PR without review

`PR Code Review` runs on `opened`, `synchronize` and `reopened`. A new commit is not required to recover a PR. A permitted review on the current head commit recovers it:

- A maintainer who has write access reviews the current head commit by hand and records the result on the PR. This is a valid recovery by itself.
- Or a person with permission closes and reopens the PR. The `reopened` event starts a fresh `PR Code Review` run on the current head commit. Do this only after the credential is verified.

Pull requests from forks do not receive repository secrets on the `pull_request` event. For those PRs use the manual review.

## Verification

Use a fresh controlled event, created after the secret change. Do not re-run an older run: it keeps its original SHA and ref, and its secret value is not proven.

1. Open a benign test issue. Say in its body that it is a credential test.
2. Open the Actions run of the `Issue Triage` workflow for that issue.
3. Confirm that the `Add to Project` and `AI Issue Triage` jobs succeed.
4. Confirm that the issue has the expected labels (`ai-triaged`, and `needs-triage` removed).
5. Confirm that the logs show no credential value.
6. Close the test issue.

Do not change the workflows or their permissions during rotation.

## Verified evidence

- PR #237 (merge commit `8009a9c`) replaced the Claude OAuth secrets with `LLAP_API_TOKEN`.
- Controlled test issue #238 started Actions run [48918390987](https://github.com/troykelly/homeassistant-abcemergency/actions/runs/48918390987). Both jobs passed and the expected labels were applied.
- The old Claude OAuth secrets and `SECRETS_ADMIN_PAT` were deleted after the merge.
- The regression test `tests/test_quality_gate.py::test_ai_workflows_route_model_calls_through_llap` blocks a return to OAuth secrets or direct vendor calls.
