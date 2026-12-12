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

If verification fails, keep the old key valid until you find the cause.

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
