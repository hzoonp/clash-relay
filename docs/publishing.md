# Publishing and promotion

Publication is downstream of Public Config v2 validation, generation, runtime qualification, current-policy audit, Promotion Guard, and the manifest-driven stable Mihomo matrix. A publisher receives already qualified and validated bytes and cannot influence node selection or routing policy.

## Public-repository production path

The production workflow is designed to run from a public repository without turning GitHub into credential storage. Real subscription URLs are supplied only through trusted Secrets on `main`; generated and qualified candidates remain on the ephemeral runner until private publication to Cloudflare Workers KV.

Pull requests use fictional sources and do not receive production subscription Secrets. Every main push runs the full reusable code-validation matrix once but does not enter the production lifecycle or receive production subscription Secrets. Manual `workflow_dispatch` and scheduled refreshes reuse that successful validation only when it belongs to the exact current main SHA; missing or mismatched validation fails closed. Manual publication still requires `publish=true`, while scheduled publication remains controlled only by `CLASH_RELAY_SCHEDULE_PUBLISH`.

The supported schedule runs every six hours and re-fetches current private subscriptions before executing generation, source audit, browsing/transport qualification, service qualification, declared client-path hardening, current-policy audit, Promotion Guard, and the complete stable Mihomo matrix for the newly generated candidate. Reusing code validation never reuses subscription bytes, qualification results, or a previous production candidate. The authorized upstream `hzoonp/clash-relay` deployment publishes when `CLASH_RELAY_SCHEDULE_PUBLISH` is unset or exact lowercase `true`; setting it to `false` suspends unattended publication. Public forks remain dry-run unless they explicitly opt in after manual bootstrap.

Every publish-capable run remains bound to the exact validated SHA. Any qualification rejection, SHA mismatch, Promotion Guard block, Mihomo rejection, ambiguous release transaction, or other mandatory-gate failure stops before activation. The same versioned rollback and compensating transaction semantics used by manual publication apply to scheduled publication.

If an explicitly or automatically published final candidate is already active, publication is idempotent: production bytes stay unchanged and the previous-release pointer is not rotated.

### Read-only release acceptance (existing deployment)

In Actions → Generate, validate, and publish → Run workflow, select `main`,
set `production_preflight=true` and leave `publish=false`. Supply
`CLOUDFLARE_KV_READ_TOKEN` as a separate Actions secret scoped to Workers KV
**Read** for the target account, without write permission. The namespaced lookup
uses the existing account/namespace variables. The writer token is not passed
to a preflight and is never a fallback when the read token is missing.
A missing read token, missing live baseline, mismatched validated SHA, conflicting
inputs or failed gate prevents a successful preflight. Both inputs false retain
ordinary dry-run semantics; it does not test the live baseline.

Acceptance requires `publication_status=preflight`, `release_phase=verified`,
`promotion_guard=passed` and `mihomo_matrix=passed`. Preflight consumes current
subscriptions/probes and reads the live baseline; it does not write release,
history, cache or metrics KV. Separate tokens can yield cold cache fingerprints:
a green preflight checks the current candidate, not a guarantee of a later release.

### Evidence after an ambiguous write

The failed Actions run summary and sanitized diagnostic retain only allowlisted
reconciliation evidence (checkpoint, recovery scope, baseline-known flag and
SHA-256 identifiers), subject to GitHub run retention. `runner_local_only` is
**not** a durable copy of private candidate bytes and does not certify remote
state. `remote_commit_verified` means the read-only comparison verified the
commit. An unconfirmed baseline or missing ID never means "first release".
Use [the reconciliation runbook](production-cutover.md) for a fresh, read-only
comparison; if immutable objects cannot be verified, keep the result unknown.
Never upload candidate/previous YAML or the recovery directory as artifacts.

## Secret masking and privacy

`CLASH_RELAY_SUBSCRIPTIONS` is one structured GitHub Secret that maps logical `secret_name` values to private URLs. The production adapter masks resolved URLs before fetch begins. No real URL is written to tracked YAML, generated candidate YAML, public summaries, or GitHub release assets.

The credential-bearing candidate never crosses a GitHub Artifact boundary. Private stage files, reports, detailed Mihomo errors, scheduler state, AI cache, production metrics, and operational SLO state remain runner/KV-private and are removed from the runner lifecycle when no longer needed.

## Canonical lifecycle

The sensitive lifecycle is owned by in-process package application APIs:

```text
Public Config v2 + private Secrets
  -> subscription fetch / sanitize / NodeInventory
  -> PolicyCompiler -> RuntimeGraph -> MihomoSerializer
  -> generated current-policy audit
  -> browsing / transport qualification
  -> ServiceQualification registry
  -> declared service client-path hardening
  -> qualified current-policy audit
  -> fetch current production baseline
  -> Promotion Guard
  -> every stable core in tools/mihomo-versions.json
  -> immutable versioned release staging + read-back verification
  -> activate fixed client-facing production key
  -> commit current/previous release pointers
  -> production proof + derived optimization state
  -> one best-effort aggregate observability boundary (metrics / scheduler evidence / SLO)
```

Scripts are thin adapters. Python production stages do not launch sibling Python scripts or exchange business results through stdout/stderr JSON. Mihomo remains an explicit external-program boundary.

Dry-run execution intentionally omits the production-only baseline/Promotion Guard and write stages while preserving the candidate-generation, qualification, current-policy audit, and real-core validation path. Publishing scheduled execution uses the same full publication lifecycle as manual `publish=true`; it does not have a shortened or alternate publisher path.

## Cloudflare Workers KV

The default public-safe declaration keeps GitHub credential-bearing publication disabled and Cloudflare KV enabled:

```yaml
publishing:
  artifact: false
  github_release:
    enabled: false
    allow_sensitive_public_release: false
  cloudflare_kv:
    enabled: true
    key: production-config
```

GitHub Actions expects:

- Secret `CLOUDFLARE_API_TOKEN` with narrowly scoped Workers KV write permission;
- Variable `CLOUDFLARE_ACCOUNT_ID`;
- Variable `CLOUDFLARE_KV_NAMESPACE_TITLE`;
- Variable `CLASH_RELAY_SCHEDULE_PUBLISH` when a public fork intentionally opts into scheduled publication or when an operator needs to suspend/restore the upstream scheduled path.

Workers KV limits a key name to 512 UTF-8 bytes, and every name in the storage layout below appends a suffix to the declared `key`. The configuration check therefore validates the whole derived set in bytes rather than the declared key in characters: the longest derived name adds 85 bytes (`.release-v1.<64 hex characters>.manifest`), so at most 427 bytes of the declared key remain usable. A longer key is rejected while the project loads and again before a release performs its first read or write, instead of failing midway through staging. The publisher keeps its own byte-limit self-check.

The complete Worker profile URL is a bearer credential and must not be copied into GitHub.

## Versioned release transaction

Existing clients continue reading the configured fixed key such as `production-config`. Private storage uses a stable storage-schema-v1 layout:

```text
production-config.release-v1.<sha256>.config
production-config.release-v1.<sha256>.manifest
production-config.current-release-v1
production-config.previous-release-v1
production-config.release-journal-v1
production-config.release-transaction-v1
```

The `v1` suffix is the private storage schema version, not the clash-relay product major version. The release ID is the SHA-256 of the exact candidate bytes.

Publication:

1. writes or verifies the immutable new config object;
2. writes or verifies its exact immutable manifest;
3. ensures the current production bytes have a versioned immutable object when a current value exists;
4. records a private intent containing only the previous, candidate, and former rollback release IDs;
5. updates and read-back verifies the fixed client-facing production key;
6. commits the previous-release pointer, then the current-release pointer;
7. verifies all three observable values and clears the intent.

There is no v2 `previous-v1` compatibility slot, write, or fallback.

If a pointer commit fails after client-visible bytes changed, the release layer attempts compensating restoration of the previous exact bytes and pointer state. An ambiguous remote PUT is followed by exact read-back before it is treated as failed. When a process stops after production changes but before pointer completion, retrying the same candidate repairs `previous` to the exact predecessor recorded in the intent, then repairs `current`. A different candidate stops while an incomplete intent remains. If production and both pointers already match the completed intent, the release layer verifies the exact immutable config and manifest for the committed release and its predecessor before clearing the intent and processing a fresh candidate. Rollback still stops while an intent remains. If production still appears to contain the old bytes, KV propagation makes the outcome ambiguous; read-only reconciliation is required before further mutation. Workers KV is therefore described as a **compensating transaction**, not a cross-key atomic database transaction.

The supported GitHub Actions production writers share one concurrency group. A direct CLI writer outside that group must be serialized by its operator; Workers KV offers no cross-key compare-and-swap lock. Transaction reads can also lag, so a contradictory or ambiguous observation stops mutation until reconciliation.

## Rollback

Manual rollback resolves only `previous-release-v1`. The pointer must reference exact immutable config bytes whose SHA-256 matches the release ID and whose manifest matches exactly.

Before activation, the historical candidate must pass the current safety contract:

1. current production/source-isolation audit;
2. current Routing V2 contract;
3. current ACL4SSR fidelity and OpenAI App route-lock requirements;
4. current OpenAI client-path audit with no historical-shape exemption;
5. every stable Mihomo core from `tools/mihomo-versions.json`.

A historical config that still parses in Mihomo but violates today's source permissions, routing contract, service hardening, or real-core matrix is not eligible for rollback. Rollback activates only through the same versioned release transaction used for normal production.

## Derived state and operational SLO

AI qualification cache and scheduler history are optimization state. Production metrics, scheduler evidence, and operational SLO history are aggregate-only observability state. After the production release commits, one internal observability service owns those optional writes; there are no standalone production metrics/scheduler publication entrypoints.

A derived-state/SLO write failure cannot convert an invalid candidate into a valid publication and cannot falsely undo a committed validated release. Later runs rebuild missing derived state through live qualification.

## GitHub source releases

The source-only GitHub Release workflow is separate from production configuration publication and is manual-only. It reads the package version from `pyproject.toml`, requires matching `docs/releases/<version>.md`, reuses the successful full main validation for the exact selected SHA, and creates a source release only when that tag does not already exist.

Generated production configuration, subscription responses, Cloudflare KV data, scheduler/cache state, node-level results, metrics, and SLO state are never source-release assets.

## Failure semantics

Any failure before production activation leaves the previous production value active. This includes subscription/schema errors, source isolation violations, qualification rejection, current-policy drift, Promotion Guard rejection, Mihomo rejection, missing Cloudflare configuration, and immutable release-staging failure.

If activation has committed and a later proof/derived-state/SLO operation fails, the release remains committed and the failure is reported as post-commit observability degradation rather than misrepresented as a pre-publication safety failure.

## Read-only reconciliation after an ambiguous commit

When a release transaction reports an unknown commit state, preserve the exact candidate and the exact production bytes observed before that attempt in private storage. Run `clash-relay reconcile-release` with `--candidate` and `--previous` to read the production key and release pointers without publishing, retrying, or compensating. For an ambiguous first release, use `--first-release` instead of `--previous`.

The command reports `committed`, `not_committed`, `indeterminate`, or `unknown`. A pending intent with incomplete or lagging observable values is `unknown`. Only `committed` and `not_committed` are conclusive; an `unknown` or `indeterminate` result requires investigation and must not be treated as permission to retry mutation automatically.

`indeterminate` means the observed production value still equals the exact pre-attempt bytes and no pending intent is visible, but the observation carries no freshness evidence, so it cannot rule out a read path that lagged a write the attempt already verified. One read-only pass cannot date its own observation path. Repeat the read-only reconciliation after the Workers KV propagation window, and only pass `--observed-after-attempt` once the observation is at least as fresh as the attempt's own read path. With that dated-read assertion the same bytes are reported as `not_committed`: the observed production value equals the exact pre-attempt bytes and no pending intent is visible on a dated observation. The release layer only attempts activation after the pending intent write — or, for a first release, the staged current pointer — has been verified by exact read-back on the attempt's own read path, and read-only reconciliation never writes. After an ambiguous commit the lifecycle therefore releases the private recovery copy only for a proven `committed`; any other verdict, `not_committed` included, keeps the candidate and previous bytes and records the reconciliation status in the recovery metadata.

The result carries `observation_freshness` to make the distinction machine-decidable: `fresh` for a `not_committed` proven by the caller's dated read, `unsupported` for an `indeterminate` observation without that evidence, and `null` when the verdict follows from the observed state itself. `requires_manual_action` is true for both `indeterminate` and `unknown`. `production_changed` is tri-state for the same reason: `true` or `false` only when the observation proves the production value, and `"unknown"` for an `indeterminate` or otherwise undatable verdict, which cannot prove the stored value was left untouched.

`clash-relay audit-release-state` reads the production value, version pointers, previous immutable object, and pending intent without writing. `clash-relay doctor --check-release-state` includes the same read-only consistency gate after Secret readiness; it reports a blocked status for an incomplete or inconsistent release. A single KV read is an observation rather than an atomic snapshot, so ambiguous results require later read-only reconciliation.

## Immutable release retention

`release-journal-v1` is private derived state. It records each successfully observed immutable release ID and its first observation epoch; missing journal state is compatible with pre-journal releases and is initialized after a later successful publication. Journal persistence is best effort and cannot change the outcome of an already committed release.

`clash-relay plan-release-retention --retention-days 30` reads the journal, live pointers, production identity, and pending intent, then emits a read-only candidate list and plan digest. It protects those references and IDs inside the retention window. Before each deletion it reads the intent again and stops if the candidate has become referenced. It never deletes a key while planning.

To execute a reviewed plan, save that exact JSON privately and run `clash-relay apply-release-retention --plan PRIVATE_PLAN.json --confirm-retention-delete`. The command recomputes the plan before mutation and rejects a stale digest. It deletes only each approved immutable config/manifest pair, then removes those IDs from the journal. An ambiguous delete response stops execution and leaves the journal unchanged for the affected remainder.

The supported production path is the manual `Apply immutable release retention` workflow. It requires the reviewed plan digest, `confirm=true`, the exact validated `main` SHA, and the same production concurrency group as publication and rollback. The workflow recreates the plan privately and refuses to delete when its digest has changed.
