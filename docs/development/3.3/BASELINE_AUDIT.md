# 3.3 baseline audit

Status: PASS for local source isolation; production qualification NOT_RUN.

- Repository: https://github.com/404404/HardwareStatus ; default branch `3.0` (protected).
- BASE_SHA: `d685ec52ec46dee75e996f25feeb48803eacf1fb`.
- DEVELOPMENT_BRANCH: `codex/3.3-topology-dashboard`, new independent clone.
- BASE_RELEASE: v3.2.2, source `bbed7567d97c584c4b204b91c76ac05db1e43252`.
- MAINTENANCE_DEPENDENCIES: v3.2.1 (`b22ea0638ef667fea5632111df05a18e840c915e`) and v3.2.2 are released ancestors. PR #66 fixes SMART; #67 fixes snapshot writer races; #68 closes documentation. The last two are on the development baseline, not in the v3.2.2 image source.
- Existing 3.3 branch / open PR: none found in branch list and open PR list at audit time. Existing staging directory is a separate non-Git deployment directory; untouched.
- EXISTING_WORKTREE_STATUS: new clone clean before changes; no existing worktree reused.
- Default branch push CI succeeded for BASE_SHA. Release images and publisher are recorded at https://github.com/404404/HardwareStatus/releases/tag/v3.2.2 .
- Reviewed source history, configured collector behavior, virtual isolation, stale handling, UniFi normalized WAN fields, existing dashboard/browser qualification, CI and candidate publication rules. Detailed contracts follow in DATA_CONTRACT_MATRIX.md.
- Rollback: discard this development branch or revert its individual commits. No production configuration or release changed.
