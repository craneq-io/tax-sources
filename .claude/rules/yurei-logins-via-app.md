<!-- yurei:harness:file id=rule.logins-via-app sha256=3ab3b961ee300b9c9b6457ba2c34539345c1b904061b03fa28789891d474d53f (managed by Yureisha, ADR 081: edits raise a decision, they are not overwritten) -->
# Logins only through Yureisha.app
Set by the operator on 2026-11-19: "if I do any new logins, I want it done through the app itself, not through the
command line", and on 2026-11-20: "we don't want to cause the user to have to log in over and over again".

- **Every new login happens in Yureisha.app**, never in a terminal. Never ask the operator to run a login command
  (`claude setup-token`, `codex login`, `yurei codex pod-login`, `yurei sessionhost credentials ensure`, `gh auth login`,
  a cloud CLI login) or to paste a token anywhere. Point them at the exact place in the app; if the app has no flow for
  it yet, that is a Yureisha gap to file, not something to work around.
- **Reuse logins that already exist.** Ask for a browser sign-in only for a first sign-in or a real expiry or revocation.
- **Credentials stay in the app**, never in the CLI, a repo, a log or an image. Never read, print, log or copy tokens,
  `auth.json`, `.credentials.json` or Secret data. Credentials keep their human gate.

A repository rule may be stricter than this one. A repository rule that loosens it is a conflict to raise with the operator, never a licence.
