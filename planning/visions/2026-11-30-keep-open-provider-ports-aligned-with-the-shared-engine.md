# Keep open provider ports aligned with the shared engine

The [provider port guide](../../docs/maintenance/provider-ports.md#use-a-dedicated-port-branch) starts new ports from the latest `main`. A refactor can change how providers retrieve data, load their code or package their catalogues while a port is in progress. Even a migration that updates every applicable provider on `main` can miss one that still lives on a port branch.

The Australian Bureau of Meteorology port illustrates why a clean merge and passing provider tests can leave work outstanding. Its existing tests passed while it still decoded the same station time-series list twice. The port adopted the engine’s handoff from acquisition to parsing and verified that it decoded the list once. [Shared retrieval program](https://github.com/RivRetrieve/RivRetrieve/issues/938) · [Australian port migration](https://github.com/RivRetrieve/RivRetrieve/commit/4db635369af81d07d91e5e93cc5fa45b17814cb1)

Changes can also affect what a port ships. The UK National River Flow Archive migration updated the provider declaration to load its code on demand and updated both the catalogue builder and the packaged files for the new columnar format. [Catalogue loading issue](https://github.com/RivRetrieve/RivRetrieve/issues/1134) · [UK port migration](https://github.com/RivRetrieve/RivRetrieve/commit/925b0ba4e95279ea4d0623c0a373ddb2a97f6c31)

## Change to the port guide

Add a short clause under “Use a dedicated port branch,” immediately before the existing Step 8 manual review paragraph. Explain how an open port can miss a shared-engine migration and assign the following responsibility to the implementing agent:

- Before requesting Step 8 review, bring `port/<provider>` up to date with `main`. Review engine and port guide changes since the previous alignment review, or since the port branched from `main` for its first review. Identify which changes apply and adapt the provider to the current contracts.
- Rerun the affected Step 6 verification on the updated branch before handing the port to the designated reviewer.
- If changes land on `main` during review that affect the port or its verification, repeat the alignment check and affected verification before merge.

This is a documentation change to the branch workflow. Step 7 covers user documentation, and the designated reviewer retains final approval in Step 8.
