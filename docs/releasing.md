# Releasing controlplane-edge

Releases for this service are container images, tagged with channel or version tags only. There is no Python package, wheel, or prepared-snapshot distribution.

- TEST pulls `runtime:latest` (and resolves it to the matching `vX.Y.Z` per infra rules).
- Production uses an explicit `vX.Y.Z` tag. Manual stable publishers verify the version tag against the qualified digest from main qualification; there are no `:test` or `:prod` channel aliases.

Public container publication and the remaining Apache repositories are tracked in [FyberLabs/infra#993](https://github.com/FyberLabs/infra/issues/993).

Pull-request and `main` checks still build and test the source, including any clean-source or secret scan already in those jobs, and then discard temporary distribution files. They do not retain or publish package artifacts.

The `0.2` runtime admission checks the tagged source and the complete built wheel. The stable and Azure publishers use the version tag to find that admission and the successful main qualification for the same revision. Both verify the image manifest and the admitted wheel digest before copying the image.

## Azure registry configuration

Set `ACR_NAME` in the `edge-azure-release` GitHub environment
before publishing. Use the registry name alone, without `.azurecr.io` or an image
path. Publication stops if the name is missing or malformed.
