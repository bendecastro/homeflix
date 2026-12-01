# homeflix — Media Server (player layer)

Updated: 2026-10-23
Decision: [ADR-0004](../../docs/decisions/adr-0004-jellyfin-media-server.md). Source:
the prior private design package.

**Jellyfin** is the media server; **Seerr** is the family request portal.

## Jellyfin

- Image: `linuxserver/jellyfin:latest` · container `jellyfin` · port **8096**
- URL: `http://jellyfin.local:8096` (also routed via Traefik at `jellyfin.local`)
- Env: PUID=1000, PGID=1000, TZ=UTC, `JELLYFIN_PublishedServerUrl=http://jellyfin.local`
- Volumes:
  - config → `${CONFIG_ROOT}/jellyfin`
  - cache → `${CACHE_ROOT}/jellyfin`
  - `${DATA_ROOT}/media` → `/data/media` (**read-only**)
- Libraries to add in-app: Movies `/data/media/movies`, TV `/data/media/tv`,
  Music `/data/media/music`.
- Paths per [ADR-0008](../../docs/decisions/adr-0008-single-filesystem-data-root-hardlinks.md).
- Imports appear via the two *arr connections (targeted plus `Library/Refresh`). Core
  initialize reconciles them; fixture-accepted only.

## Seerr (requests)

- Image: `ghcr.io/seerr-team/seerr:${SEERR_TAG:-latest}` · port **5055** · `seerr.${DOMAIN}`
- Config → `${CONFIG_ROOT}/seerr`; fixed UID/GID 1000, `init: true`.
- Repository migration accepted in ADR-0012 (2026-10-23); live migration pending.
- The family-facing "request a movie/show" front door; wires to Jellyfin + Radarr/Sonarr.

Seerr is the shipped request portal ([ADR-0012](../../docs/decisions/adr-0012-seerr-request-portal.md));
Overseerr is not shipped. Seerr is deployed on the owner's host and `verify core` passed
on 2026-12-01 (work item 001).

## Transcoding

Celeron/8GB host (ADR-0002): prefer **direct play**; verify QuickSync before promising
transcoded streams. Transcode cache is on the SSD.

## Accounts

An admin account plus one per household member; consider per-user libraries / parental
limits for kids. Ties into remote access — `project/networking-remote-access.md`.

## Open / to verify

- [ ] Jellyfin client app exists and works on each family device.
- [ ] Hardware transcode works (QuickSync).
- [ ] Remote access for off-LAN family — currently LAN-only ([ADR-0006](../../docs/decisions/adr-0006-traefik-local-remote-access-open.md)).

## Links
- [Overview](../overview.md) · [Storage](storage.md) · [Acquisition](acquisition-stack.md)
- [Networking](networking-remote-access.md) · [Media naming](../../.bc-agent/conventions/media-naming.md)

## [2026-08-04] Overseerr dropped from the shipped compose

The 2026-08-04 compose rebuild dropped Overseerr (ADR-0004 chose the predecessor request portal). Overseerr is not a live alternative in the shipped stack.

## [2026-08-13] Default DOMAIN is homeflix

Ship `DOMAIN=homeflix` ([ADR-0010](../../docs/decisions/adr-0010-lan-dns-naming.md)). The `jellyfin.local` URLs above are the pre-ADR-0010 snapshot. `.local` is mDNS-only; operators must serve `*.homeflix` locally.
