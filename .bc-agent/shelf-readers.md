Shelf readers verified: v3
Verified: 2026-12-16

Readers of `work_index.py --json` for this project (inventory: the only parser found on the
maintainer's machines is the agent dashboard; other tools only regenerate `work/README.md`).

- Agent dashboard, commit cea8131, deployed and running on all three maintainer machines (2026-12-16 10:48 UTC).
  - Legacy (format 1–2, no shelf): `server/work-index.test.ts` fixture `legacy` and `before` show the item as a draft and count it as one.
  - Populated (format 3, one shelved item): fixture `mixed` shows the item under Shelved, with no rank or order, outside draft totals, and never orderable or written to `order.md`.
  - Restored history (format 3, shelf only in history): fixture `restored` shows the item as a draft again.
  - A format newer than 3 is rejected with its own error, also from the disk cache.
  - Evidence: full dashboard suite 445 passed at cea8131; fixtures are byte-identical to `concepts/bc-setup-project/tests/dashboard/`; independent review approved the change; each deployed service reports a `shelved` count in its overview.

Invalidate this record when a reader changes, and recommit only after rechecking.
