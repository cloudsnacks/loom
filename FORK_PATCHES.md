# Fork patches

`cloudsnacks/loom` is a fork of [awslabs/loom](https://github.com/awslabs/loom). It stays as
close to upstream as it can and carries only the seams Kattle needs: the backend interface,
plugin loading, a frontend extension registry, branding from configuration and additive
database columns. Everything else lives in
[cloudsnacks/kattle](https://github.com/cloudsnacks/kattle), which references this fork at a
pinned commit. The design is `docs/design/0001-kattle.md` in that repository.

## Rules

- Change an upstream file only at a seam, and list it below with why.
- New code goes in new files.
- Database changes are additive: nullable columns and new tables, so upstream migrations keep
  applying.
- Every upstream file changed here carries a notice at its top that it was modified by
  cloudsnacks (Apache-2.0 section 4(b)).
- Each seam is written so it can be offered upstream as it is.

## Syncing with upstream

`.github/workflows/upstream-sync.yml` runs every Monday. It merges `awslabs/loom` `main` into a
`sync/<date>` branch and opens a pull request. If the merge conflicts, it opens an issue
instead, and an agent session resolves the conflicts on that branch. A person merges every
sync. We merge, never rebase.

## Patched upstream files

| File | Why | Offered upstream |
|---|---|---|
| `NOTICE` | Adds the cloudsnacks line for this fork | n/a |
