<!-- yurei:harness:file id=rule.no-webhooks sha256=24d8427a97065f1b84c75be886a69680911b72a05c7cc2e630ffda6434ca74cb (managed by Yureisha, ADR 081: edits raise a decision, they are not overwritten) -->
# No webhooks
Set by the operator on 2026-11-30: "we shouldn't have any webhooks at all, please ensure this is part of yureisha's
harness, because it's insecure". An inbound endpoint with a shared secret is a standing door into the system; the
estate has no inbound path by design (controllers only make outbound signed calls).

- **Never create, propose or rely on a webhook**: no forge repo or org webhooks, no GitHub/GitLab App webhook endpoint
  (App manifests keep `hook_attributes` inactive), no SaaS callbacks (Stripe-, Slack- or Linear-style), no cloud event
  push endpoint exposed to the internet, and never a tunnel (ngrok, cloudflared and the like) to receive one.
- **Never open an inbound listener for third-party events.** Integrations pull: outbound polling (conditional GETs, an
  event list API) or an authenticated outbound stream or queue the system itself reads, as Yureisha's GitHub watcher does.
- **If a feature seems to need one** (payments, chat integrations), stop and raise a Decision that names the provider
  and the outbound alternative, e.g. polling the provider's event list, or a queue the provider writes to inside the
  user's own cloud account that the system reads.
- Never weaken this for "just testing": a test webhook or tunnel is still a door.


A repository rule may be stricter than this one. A repository rule that loosens it is a conflict to raise with the operator, never a licence.
