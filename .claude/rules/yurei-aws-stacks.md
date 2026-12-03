<!-- yurei:harness:file id=rule.aws-stacks sha256=2fa465314181f7d44f06699f3c11b1e60226bded656a59432fd08f652a2316f6 (managed by Yureisha, ADR 081: edits raise a decision, they are not overwritten) -->
# AWS stack management

- Register the project, repository, stack, AWS account, region, and exact role before operating a stack. A repository can document its AWS resources. Only controller operator configuration grants a route.
- AWS stack commands run in the project's verified native Darwin k3sm host with its own time-boxed AWS access window. Use the project stack adapter and the operator connection for registered readback. A missing route, credential, or verified host holds the operation.
- Record the reviewed source revision, digest of promoted artifacts, AWS target and reviewed change set before applying a change. The current release approval, role and resource restrictions govern execution. Repeat approval if the reviewed inputs change.
- Use the project's declared deployment adapter for plan and apply. Keep registration and evidence free of credentials, parameters with secrets, raw stack outputs, and tool logs that expose values.
- Confirm the exact stack and status after execution. Use recorded recovery instructions if deployment fails or leaves partial changes. Hold verification until the deployed state is confirmed.
