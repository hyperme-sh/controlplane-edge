# Agent instructions

Standing engineering, deployment, tagging, and AI workflow rules live in
[FyberLabs/infra `AGENTS.md`](https://github.com/FyberLabs/infra/blob/main/AGENTS.md).

Product design, architecture, and the feature roadmap live in
[hyperme-sh/docs](https://github.com/hyperme-sh/docs).

## Controlplane edge development

Read README.md. Preserve tenant/authentication boundaries, credential exchange,
proxy streaming and public-path restrictions. Run `bash scripts/check-package.sh`.
Use mocked upstreams and local test servers, not deployed providers or consumers.

## Component dependencies

Components never call, pin or import workflows or code from their
parent/consumer repo. The parent pulls the component's version-tagged artifact.

## Azure runtime publication

Publish the approved runtime version tag with the repository-scoped Writer.
Verify the digest that the version tag resolves to after publication.