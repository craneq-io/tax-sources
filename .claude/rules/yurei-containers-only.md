<!-- yurei:harness:file id=rule.containers-only sha256=5024cf01219bad8231c02c8a22d27d8d715ba2438d04f3fa4e3fd77dd404b807 (managed by Yureisha, ADR 081: edits raise a decision, they are not overwritten) -->
# Containers only (supply chain)
Set by the operator on 2026-11-16: "please make it a rule across EVERY repo that we are to run things in containers on
purpose because of supply chain issues", and "no console is allowed to install things on the host machine, and can only
run things in containers".

- **Never install software on the host Mac.** This rules out (never on the host): brew/port install, upgrade or tap;
  never global pip, npm, pnpm, yarn, cargo, go install or gem; never curl|sh installers; never writes to /Applications;
  never sudo installs.
- **Toolchains, databases and services run in k3sm pods** (native Darwin, arm64) or in the project's dollhouse.
- **If a tool is missing from an image**, add it there, pinned and checked against its sha256, or stop and ask the
  operator. Never fall back to the host.
- **Host-native exceptions:** the yurei build queue's swift/xcodebuild, plus git, gh, kubectl and the k3sm CLI.


A repository rule may be stricter than this one. A repository rule that loosens it is a conflict to raise with the operator, never a licence.
