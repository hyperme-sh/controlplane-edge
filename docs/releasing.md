# Releasing controlplane-edge

Releases for this service are container images, tagged with channel or version tags only. There is no Python package, wheel, or prepared-snapshot distribution.

- TEST uses the `:test` channel tag.
- Production uses a version tag, and the `:prod` channel tag as the moving alias. The publisher verifies the version tag against the qualified digest.

Public container publication and the remaining Apache repositories are tracked in [FyberLabs/infra#993](https://github.com/FyberLabs/infra/issues/993).

Pull-request and `main` checks still build and test the source, including any clean-source or secret scan already in those jobs, and then discard temporary distribution files. They do not retain or publish package artifacts.

The `0.2` runtime admission checks the exact version tag and builds its declared wheel for comparison. The stable GHCR publisher uses that admission and the matching qualified main runtime. Azure copies the same digest from the successful stable publisher run. Existing releases with a `runtime.json` asset remain valid sources for the Azure publisher.

## Owner release order

Every step is run by the owner, and each is owner-approved for that exact version.

1. Tag the version on `main`.
2. `Version authority` (`.github/workflows/version-policy.yml`) runs on the tag.
3. `Publish stable OCI runtime` (`.github/workflows/publish-stable-runtime.yml`) promotes the image. After promotion its `release` job creates the GitHub release `Edge <version>` on the existing tag and attaches the runtime record as `runtime.json`. A rerun succeeds when the release already carries an identical `runtime.json`, uploads it when the release has none, and fails when the existing `runtime.json` differs. It never moves a tag or overwrites an asset.
4. `Publish the protected API edge runtime to Azure` (`.github/workflows/publish-azure-runtime.yml`) reads that release's `runtime.json`.
5. Infra `rebuild-production-edge.yml` in FyberLabs/infra rebuilds the production Edge origin from the same release.
