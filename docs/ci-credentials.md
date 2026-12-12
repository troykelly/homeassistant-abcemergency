# CI AI Credential: Ownership and Rotation

This runbook covers the `LLAP_API_TOKEN` GitHub Actions secret. The AI workflows `issue-triage.yml` and `pr-review.yml` use it. Every model call goes through LLAP (`https://llap.sy1.ovh.aperim.net`). See issue #159 and PR #237.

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
4. Verify (see below).
5. After verification passes, the issuer revokes the old key at LLAP.

If verification fails, keep the old key valid until you find the cause. Then follow the rollback steps below.

## In-flight jobs before revocation

GitHub reads a secret when a job starts. A job that started before the replacement can hold the old key until it ends. Neither `issue-triage.yml` nor `pr-review.yml` sets `timeout-minutes` or `concurrency`, so a job can run up to the GitHub default of 360 minutes. In `pr-review.yml`, the `wait-for-ci` job waits up to 10 minutes. Then the `AI Code Review` job starts and reads the secret.

Before step 5 (revocation), the administrator does this:

1. Open Actions and filter for the `AI Code Review` and `Issue Triage` workflows. Check the `in progress` and `queued` runs.
2. Let each `in progress` run finish. Do not cancel it. A run that is cancelled loses its result and can leave a PR or issue without its review or labels.
3. A `queued` job reads the secret when it starts. After the replacement it gets the new key. It does not need the old key. A queued job that starts before the replacement is an in-flight job: let it finish.
4. If a run is stuck, re-run it after verification passes. A re-run reads the new secret. Cancel a stuck run only when the issuer accepts that the result is lost.
5. Wait until no run of these two workflows is `in progress` and each remaining `queued` run was created after the replacement.
6. Only then does the issuer revoke the old key.

Do not revoke the old key while an in-flight job can still use it. It would fail that job with an authentication error.

## Rollback

Use rollback when verification fails and the replacement key is the cause (for example, the new key is rejected, rate-limited too low, or wrongly scoped).

1. Do not revoke the old key. It must stay valid until verification passes. Keep it in approved custody (the issuer's approved secret store). Do not copy it to chat, issues, logs or files.
2. The issuer passes the old key to the administrator through the approved secret channel. If the old key was already revoked, the issuer issues a new dedicated key instead and starts safe rotation again.
3. The administrator restores the prior key: replace the `LLAP_API_TOKEN` Actions secret with it. Paste the value directly into the GitHub secret form.
4. Verify recovery with the Verification steps above. Both jobs must pass and the expected labels must be applied.
5. Re-run any `AI Code Review` or `Issue Triage` run that failed because of the failed replacement key.
6. The issuer revokes the failed replacement key at LLAP. Find the cause before the next rotation.

If recovery verification also fails, stop. Keep both keys valid and escalate to the issuer to find the cause. Do not change the workflows.

Rotate on a suspected leak, on a change of role holder, and on the schedule that the issuer sets.

## Verification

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
