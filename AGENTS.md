# AGENTS.md — Workspace content integrity remediation

## Mission and scope

Restore end-to-end chapter identity, completeness, cache integrity and truthful inspection/export status. Implement the remediation in this branch; do not merge into master without approval. Preserve existing user workspaces and authorized-access boundaries. Do not treat deduplication or EPUB formatting as a substitute for recovering the correct narrative. Prefer a single shared validation contract over independent heuristics in each caller.

## Incident evidence and reproduction

The reported incident involves Nine Star Hegemon Body Art, Volume 13, and a separate archived workspace (nine-star-hegemon-a175603f28.zip). The prior incident analysis reported 1,613 exported chapters, 19 exact duplicate pairs, 51 partial duplicate pairings, and 284 chapters containing Loading...; workspace observations included 7,330 records, 1,539 embedded-source-URL mismatches, 1,710 stored-text-hash mismatches, and 11,697 historical rename_collision records. These are reported baseline observations, not assertions to hard-code. Reproduce and independently verify counts, normalization, selection scope and artifact correspondence before relying on them. The archive and exported EPUB represent different snapshots; the exact GUI run reporting zero corruption and the browser-side origin of every duplicate are not established. Keep full copyrighted narrative fixtures and credentials out of version control; use local user-provided artifacts for optional audit and synthetic fixtures for committed tests.

## Confirmed source defects to address

- workspaces/epub_project.py: finalize_and_repair() records rename_collision but still updates record.file and volume_chapter_index to the occupied destination. Its rename scheduling is not safe for swaps, cycles or interrupted operations. Duplicate summaries use stored hashes, not verified current bodies, and are not integrated into inspection.
- load_cached_chapter(), scan_downloaded_chapters(), inspect_selected_chapters(): existence, minimum length (default 500) and three paywall markers are insufficient. They do not verify embedded source identity, current body hash, loading artifacts or cross-chapter duplicates.
- services/playwright_chapter_crawler.py: _goto() waits for DOMContentLoaded and a fixed sleep; _try_nav_next() waits for URL change and a fixed sleep. Neither proves the requested chapter body is ready. fetch_chapters() captures HTML before _guard_preview() can wait for a changed DOM, then parses the earlier snapshot. It labels the extracted body with the planned URL/title without verifying actual content identity. Parallel workers require independent page ownership.
- extract/content.py: broad fallback containers can capture unrelated UI or stale content. Nested block extraction can duplicate text; test this rather than assume it caused the incident.
- cli/run_crawl.py: cache reuse trusts the weak validator; missing results are skipped, finalization errors are emitted as status, and success can be returned despite incomplete work. GUI remediation currently routes through ordinary cache reuse, so newly detected issues must not be silently reused.
- gui/main_window.py and gui/chapter_inspection_dialog.py: health claims reflect only the limited scan; retry and status need to reflect the shared integrity contract.

## Phase 0 — Establish reproducible baseline

Inspect the current source, tests, workspace schema, discovery/tree identities and export path. Create an offline, read-only audit that compares tree selection, URL/global indexes, records, actual XHTML metadata and normalized body hashes, and exported bodies. Report unique affected chapters separately from issue counts; distinguish exact duplicates, partial/prefix overlap, incomplete content, identity mismatch, missing content and historical issues. Record commands, baseline results and uncertainties. Never mutate the original archive or overwrite the user's export.

## Phase 1 — Prevent identity corruption (P0)

- Define a stable chapter identity based on canonical source URL or a verified provider chapter ID, scoped to the series. Keep presentation order, volume assignment, title and global index separate from storage identity. Define conservative URL normalization; do not collapse distinct chapters.
- Replace positional storage paths with stable identity-based paths or an equivalently safe immutable mapping. Enforce uniqueness of identities and file ownership. Preserve discovery order for export independently of storage paths.
- Implement a versioned migration for legacy workspaces. Inventory all files (including orphans), read embedded source_url, verify body hashes and construct a proposed mapping. Recover only unambiguous matches; quarantine ambiguous or missing content for authorized re-download. Embedded identity alone cannot prove body correctness.
- Stage and validate migration before committing; use atomic publication or a recoverable transaction/journal, with backups, interruption recovery, collision handling and idempotence. Never repoint a record to an occupied file belonging to another identity. Do not silently discard or overwrite original files.
- Make finalization a deterministic metadata/index rebuild, not destructive renumbering. Validate URL/global indexes, record-to-file bijection, expected identities and manifest/spine references. Preserve global chapter identity through the crawler and pipeline where available.
- Prevent concurrent workspace writers from corrupting state; test locking or equivalent serialization and atomic writes.

## Phase 2 — Validate acquisition and persistence (P0)

- Replace fixed sleeps as readiness criteria with bounded condition-based waits for the expected chapter identity, correct content container, resolved loading state and stable complete body. URL alone is insufficient; verify provider-specific chapter identity where available. Use a fresh coherent DOM snapshot after readiness and any preview grace period.
- Reject unresolved loading UI/placeholders, known paywall artifacts, empty/invalid content and mismatched identities. Avoid treating legitimate narrative uses of words such as loading as corruption; use DOM/context and explicit marker patterns.
- Restrict extraction to validated chapter containers; fail closed when identity or container is uncertain. Ensure nested blocks do not duplicate prose. Preserve legitimate narrative text.
- Treat minimum length as a weak configurable heuristic, not proof of completeness. Use contextual length anomalies and partial/prefix overlap as suspect signals; distinguish confidence levels and legitimate short chapters.
- Detect normalized exact body duplicates across distinct chapter identities and substantial prefix/paragraph overlap. Exclude headings and non-narrative boilerplate from comparison. Use indexed hashes/fingerprints and bounded candidate comparisons rather than quadratic all-pairs scans. Do not automatically choose which duplicate is correct.
- Use bounded retries with explicit failure reasons; verify page ownership and isolation for parallel downloads. Preserve existing access restrictions; never bypass a paywall.
- Validate before marking downloaded or publishing a file. Persist provenance, canonical identity, normalized body hash and validation version. Keep invalid candidates separate from verified cached content.

## Phase 3 — Shared cache, inspection and remediation contract (P0)

- Implement one validator used by acquisition, cache loading, workspace scan, selection inspection and pre-export checks. Recompute canonical body hashes from actual XHTML; distinguish integrity hashes from duplicate-detection fingerprints. Ensure consistent normalization across write/read/repair.
- Verify record identity, embedded identity, file ownership, parseability, hash, readiness artifacts, completeness signals and duplicate relationships. Check selection coverage and index consistency. For duplicate checks, consider the relevant workspace context even when only one affected chapter is selected.
- Report structured per-chapter issues with identity, path, evidence, severity, retryability and related identities. Include missing/not-downloaded, identity mismatch, hash mismatch, path collision, loading artifact, duplicate body, partial overlap and suspicious length. Keep historical events separate from current unresolved issues.
- Make cache reuse conditional on current validation. Explicit repair/re-download must bypass or invalidate suspect cache entries; replace only after successful validation. Do not mark an issue resolved until the replacement passes inspection. Preserve prior content on failed retries.
- Make GUI download badges, inspection, repair and export status consistent. Report selected, verified, suspect, failed, missing and unique affected chapter counts. Zero issues must mean zero issues under the documented validation scope, not simply zero recognized paywall markers.

## Phase 4 — Export integrity and recovery (P0)

- Preflight the entire requested selection against the shared validator before publishing output. Block normal export on unresolved integrity failures or missing chapters. If partial export is supported, require explicit user choice and label it incomplete with a manifest of omissions; never silently publish it as complete.
- Verify one-to-one correspondence between selected identities, exported bodies and intended reading order; verify chapter count and EPUB manifest/spine integrity. Stage output and publish atomically; do not overwrite a known-good export with an invalid one.
- Return meaningful subprocess status and structured results for incomplete downloads, finalization failures and export failures. GUI success must depend on verified completion, not merely exit code or file existence.
- Provide a dry-run recovery report for the incident workspace, then recover unambiguous local mappings and re-download unresolved chapters only through authorized access. Reinspect and compare the resulting export. Do not claim full recovery without evidence.

## Regression tests and acceptance criteria

Add deterministic tests using synthetic XHTML, workspace records and mocked browser transitions; run the existing suite and document commands/results. At minimum cover:

1. Rename collisions, swaps, cycles, sparse selections, volume reordering, discovery refresh, repeated migration, interrupted migration and concurrent writers: no identity loss or silent overwrite.
2. Record pointing to another chapter's file, mismatched embedded URL, tampered body, stale hash, orphan file, missing file, malformed XHTML and inconsistent indexes: inspection flags them and cache rejects them.
3. A body longer than 500 characters containing unresolved loading UI; delayed hydration; URL changing before body; stale HTML captured before preview resolution; wrong chapter after redirect; parallel tabs: no invalid content is accepted.
4. Exact duplicates under distinct URLs, partial-prefix duplicates, legitimate repeated boilerplate, legitimate short chapters and legitimate narrative use of loading: classify accurately without deleting narrative or guessing ownership.
5. Explicit retry of suspect content actually fetches again; failed retry preserves prior data and unresolved status; successful replacement clears only verified issues.
6. Missing selected chapters, finalization exception, duplicate content and identity mismatch prevent a normal successful export. Valid cached selections export without unnecessary network access. Export order, count, manifest and body mapping match selection.
7. Offline audit against the supplied incident artifacts (when available) detects known failure classes and records independently verified counts. No full narrative content or secrets in committed fixtures or logs.

## Definition of done and reporting

All P0 phases implemented with tests; no silent record/file reassignment; no acceptance of known incomplete or mismatched content; no false healthy status for known corruption; safe migration and repeatable audit; verified export or explicit failure. Document schema changes, migration/recovery commands, validation scope, residual uncertainty, test results and any decisions or deviations. Do not claim browser causality or complete recovery without reproducing it. Keep commits focused and do not modify unrelated features. This file is the implementation plan, not evidence that remediation has already been performed.
