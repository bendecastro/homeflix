# Seerr migration

Why: Jellyseerr 2.7.3 is archived and lacks fixes for a high-severity path-traversal advisory and four medium data-leak advisories; Seerr is its maintained successor ([ADR-0012](../../../docs/decisions/adr-0012-seerr-request-portal.md)).
Done when: the repo ships the `seerr` service, the setup CLI configures and verifies it, all tests pass, docs and wiki say `seerr`, and the owner's deployment runs Seerr with its migrated requests, users and settings intact.
Stage: now
Blocked by: nothing

The full migration plan, with exact commands, validation, risks and rollback, is in
[migration-plan.md](migration-plan.md). Repository steps 1–6 are done; fixture validation
does not establish live Seerr API compatibility.

## Steps

- [x] Repository steps 1–6 (image, CLI, ownership, tests, docs, wiki).
- [x] Answer where LAN DNS for `*.homeflix` is served for the owner (router, Pi-hole or hosts); a wildcard record makes step 10 a no-op.
- [x] 7. Stop the old container (flushes the SQLite WAL).
- [x] 8. Archive the old config directory and confirm `settings.json` and `db/db.sqlite3` are in the archive.
- [x] 9. Rename the config directory to `seerr` and give it to UID/GID 1000.
- [x] 10. Add `seerr.homeflix` to LAN DNS wherever `jellyseerr.homeflix` is served.
- [x] 11. In the deployment checkout, back up `.env` and the override, pull the change, and rename `JELLYSEERR_TAG` and the override block.
- [x] 12. Pull and start `seerr`, watch logs until its migration finishes, then remove the old container.
- [x] 13. `scripts/homeflix verify core`; log in via Jellyfin; confirm existing requests, users, Radarr/Sonarr connections and Discover → Networks.

## Outcome

Done 2026-12-01. Seerr runs on the owner's deployment (`ghcr.io/seerr-team/seerr:latest`,
up 13 days; config directory `seerr`, no `jellyseerr` directory left), and `seerr.homeflix`
resolves on the LAN. Steps 7–12 were carried out on the host earlier but never ticked here;
they are ticked from that evidence. Step 13, checked 2026-12-01: `scripts/homeflix verify core`
reports `verified` (seerr: initialized with exact internal default services); the Seerr API
shows 23 existing requests, the users present, and Radarr and Sonarr connected as defaults.
Not re-checked by an agent: signing in through Jellyfin and Discover → Networks.
