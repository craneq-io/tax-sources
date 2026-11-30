<!-- yurei:harness:file id=rule.no-hosted-ci sha256=aaf394d8137bb3f3064c1ebb6710115de674568acc652d6f1844c870daa060bf (managed by Yureisha, ADR 081: edits raise a decision, they are not overwritten) -->
# No CI on GitHub
Set by the operator on 2026-11-16: "we should not be building anything with CI runners ever, make that a rule please,
it's too insecure", and "ci in github* nothing should ever be there in any project".
- No GitHub Actions workflows, of any kind, in any project, ever. GitHub Actions stays disabled on every repo, and no
  other hosted CI runner is used either.
- Gates run locally through the repo's own scripts, in k3sm pods, via the yurei build queue.
- Dependabot config is not a runner, so it may stay unless the operator says otherwise.

A repository rule may be stricter than this one. A repository rule that loosens it is a conflict to raise with the operator, never a licence.
