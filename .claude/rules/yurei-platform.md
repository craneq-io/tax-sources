<!-- yurei:harness:file id=rule.platform sha256=1517b1821ba983c0a58517f166c983d6dff61e16bf2b40d4adde427a99558dfa (managed by Yureisha, ADR 081: edits raise a decision, they are not overwritten) -->
# Platform: arm64 + Darwin everywhere
Set by the operator on 2026-11-14: "generally we want to use arm and darwin for everything, the only exception is the
talos estate for stockkitty … this includes site serving, aws, etc."

- **Architecture is arm64**, always. Never add x86_64/amd64 builds, images, runners or instance types.
- **OS is Darwin** wherever we control it. k3sm is a native Darwin Kubernetes, so pods run macOS processes. Never plan,
  default to or add Linux or VM pods, Linux build runners, or Linux containers for our own workloads.
- **AWS:** all compute is arm64/Graviton: Lambda `Architectures: [arm64]`, Graviton EC2 and Fargate. Lambda and Fargate
  only run Linux. Darwin on AWS means EC2 Mac dedicated hosts, which have a 24-hour minimum and cost hundreds of dollars
  a month. Never silently pick either one: state the tradeoff and get the operator's choice. Static hosting on S3 and
  CloudFront has no OS and is fine.
- **Site serving** follows the same rule: arm64, Darwin where we host it ourselves.
- **The only exception is stockkitty's Talos (Linux) estate.** Leave it as it is, and don't extend the exception to
  anything else.
- If a dependency or tool has no arm64 or Darwin build, stop and tell the operator. Don't fall back to x86 or Linux
  quietly.


A repository rule may be stricter than this one. A repository rule that loosens it is a conflict to raise with the operator, never a licence.
