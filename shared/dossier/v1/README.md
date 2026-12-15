# Dossier v1 inputs, evidence rules and export formats

Use [schema.json](schema.json) to check the submitted dossier shape. Pass a separate trusted context to project current, permissioned evidence for the requested audience. The same invented test inputs check the Python and TypeScript implementations offline.

## Shapes and limits

### Schema subset

- The root validates the evidence envelope. The same document defines trusted controls at `#/$defs/context` and the result at `#/$defs/output`.
- Objects are closed. Fields listed as required must appear, including fields that accept `null`.
- Supported Draft 2020-12 keywords: `$schema`, `$defs`, `$ref`, `title`, `description`, `type`, `properties`, `required`, `additionalProperties`, `enum`, `const`, `anyOf`, `items`, `maxItems`, `uniqueItems`, `minimum`, `maximum`, `minLength`, `maxLength` and `pattern`.
- References are local `#/$defs/<name>` only. Patterns use the ECMAScript-style ASCII expressions in this file.
- A test-only schema checker checks keys at each schema node and reads definitions and property names as maps. It does not call a projector.

### Envelope decoding and size limits

Projectors take one UTF-8 JSON envelope page plus detached context. Count the envelope bytes before decoding and reject overflow instead of trimming:

- Reject malformed UTF-8, unpaired surrogates, duplicate object keys, JSON nesting over 16 containers, and any C0, DEL or C1 control character in string values.
- **Per-envelope bounds:** 262,144 UTF-8 bytes, 256 proofs, 100 entities, 512 relations and 64 receipts. Other table bounds are explicit in the schema.
- **String bounds:** URI length is at most 2,048 UTF-8 bytes, and fit note length is at most 200 UTF-8 bytes. Schema string limits count Unicode scalars. Apply the byte limits independently, including for non-ASCII fit notes.
- These page rules govern one submitted projection and leave retained database history intact.

### IDs, dates and request kinds

- Use namespaced ASCII IDs, and write Steam app IDs as positive decimal strings that fit in an unsigned 32-bit number.
- Validate date-only values as real Gregorian dates and UTC instants as exact seconds with four-digit years `0001` through `9999`. Reject invalid days, leap seconds, offsets and fractional seconds.
- An unknown publication date uses `null` and a named reason. A date-only publication is historically available from the start of the following day in UTC, which treats the entire publication day as uncertain.
- A `steam_url` request includes `input_url` equal to `https://store.steampowered.com/app/<target_app_id>/`. Other requests set it to `null`.
- A `manual_comps` request holds three to five different candidate app IDs. Any request may have fewer than three eligible confirmed comps.
- An eligible confirmed comp has a usable Steam app proof for its app ID.
- A confirmed demo has `review` set to `confirmed`, a different base app ID, `demo_status` set to `active` or `recent`, and a usable IGDB game proof.
- Base entries use `null` base and `not_applicable` demo status. When a base is also present, it must have kind `base`. Evidence of other confirmed comps is never a substitute for a missing one.

## Trusted controls and time

### Context controls

- Outside the submitted envelope, the future application resolves the authenticated owner, authorized game, requested audience permission, trusted UTC clock, current policy revisions, exact approval tuples, opt-out lists of hidden entities and proofs (`suppressed_entities` and `suppressed_proofs`), and permitted ISO currency codes.
- The pure projector receives the result of those checks as a separate argument, and the caller must keep that argument on a trusted path.
- `owner_scope` and target in the envelope must exactly match the trusted controls, and the requested audience must be granted.
- `as_of` must be at or before `now`.
- Context keys appearing in the envelope are rejected as unknown fields. Projection performs no network I/O or system-clock lookup.

### Exact approvals in trusted context

An approval is a closed record supplied independently by the application. Match every field of its embedded record against the submitted record, including IDs, source, policy, dates, status and note where present. Match object fields by value and fields with set semantics by membership. An evidence reference is the exact pair `{proof_id, observation_id}`, usable only when the named observation is the currently permitted selection for that proof at the requested `as_of`. Approval is effective from its UTC `approved_at`, inclusive. An approval dated after `as_of` supplies no historical authority.

| Detached control | Exact records and bindings |
| --- | --- |
| `proof_approvals` | `proof`, `capture` and `observation` rows, keyed by observation ID. The exact capture and observation cover source, type through the proof, canonical URL, payload version and all dates. |
| `entity_approvals` | Exact `entity` row keyed by ID, and `provenance_observation_id` of its usable identity proof. A contact needs its own usable `contact_observation_id`, or null when none is approved. |
| `comparable_approvals` | Exact `comparable` row keyed by app ID, plus `evidence` references to the selected revisions of its supporting Steam and, where required, IGDB proofs. Only referenced, usable evidence counts. |
| `relation_approvals` | Exact `relation` row keyed by relation ID, including subject, game, kind, decision, note and `observation_id` for its proof. Also bind the subject's selected `entity_provenance_observation_id`. |
| `alias_approvals` | Exact `alias` row keyed by alias ID, including the two entity IDs and `evidence_observation_id`. Bind both selected provenance revisions using `alias_provenance_observation_id` and `canonical_provenance_observation_id`. |
| `community_approvals` | Exact `review` row keyed by community entity ID, its selected `entity_provenance_observation_id` and one exact `thread` and `rules` reference. Both must match independently eligible relations for that community and the exact target. |
| `check_approvals` | Exact `check` row keyed by check ID, including kind, target, entity, source scope, status and `evidence` reference. Bind the submitted entity's selected `entity_provenance_observation_id` before alias resolution. |
| `target_title_approval` | Null or one approval containing exact `app_id`, `title` and `provenance`. Provider provenance also binds the exact proof and observation. |

- The context contains at most one tuple for each key in the table. Duplicate keys, inconsistent tuple references within a tuple and malformed trusted dates are `invalid_context`.
- An unmatched trusted tuple grants no disclosure. A newer detached proof approval or check effective by `as_of` can still block fallback when the submitted record is absent.
- A record with missing, mismatched or future approval stays unusable. Its data may produce an unresolved entry when the entity itself remains eligible, but it cannot enter `net_new`, publish an exact contact or create a verified claim.
- An approved row also needs a matching policy and scope, must not have expired, and must not be hidden by an opt-out.
- Test fixtures need independently authorized tuples too. Test-only controls come from fixture code alone, and a normal application adapter never produces them.

### Historical time and expiry

- Historical selection considers only captures, observations, reviews and approvals known by `as_of`.
- Expiry, rights and opt-outs are always checked against the present, including in historical views.
- A verified observation is usable only when its full approval matches, it was captured, observed and verified by `as_of`, and its known publication is available by then.
- Capture precedes or equals observation, observation precedes or equals verification, and expiry must follow the last recorded observation or verification. At exact expiry the item is unavailable.

### Captures, payload versions and retention

- Capture records source, policy version, rights basis, allowed operations and outcome. Observations record payload versions and evidence dates.
- Keep a single proof ID across refreshes. Each proof's payload version is unique, increasing with observation time.
- Pick the highest payload version observed by `as_of` from complete captures. A newer complete revision with detached approval effective by `as_of` blocks fallback even when the submitted page omits that revision.
- Disclosure still requires the exact submitted record, approval and current permission. An unapproved, unverified or unavailable newer complete revision blocks fallback.
- Every newer observation needs exact proof reapproval even if the URL is unchanged. A relation, alias, check, contact or title tied to the old revision also needs an approval for the new binding.
- Partial and failed captures never supply a projection or renew an older expiry, though they can remain separately in capture history.
- Retain authorized first-party history and opaque receipts according to policy. Provider observations and provider receipts require finite expiry.
- Quarantine blocks access while disposition is pending. It does not satisfy an outside refresh or deletion obligation.

### Capture and current policy checks

- To use an item, its capture policy and current policy must agree on ID, version, source, rights basis and data class. A newer or inactive policy requires a newly authorized item before it may be exposed.
- Both operation records must permit `capture`, `retain` and `display`, and both must allow `export` for a share, public or export projection. The current policy must grant the exact audience.
- A missing, inactive or changed policy withholds the item. Contradictory references to the same exact policy revision, including mismatched source, rights basis or data class, reject the envelope.
- Candidate checks and their supporting observations each use the rights test and need finite expiry when sourced from a provider.
- A policy is a supplied decision, not an assertion that any provider allows collection or sharing.

## Sources, identities and evidence

### Canonical URL syntax

Every disclosed URL must be an exact canonical HTTPS source link. Syntax accepts lowercase ASCII host names and the exact path forms below. Require the host in the relevant trusted policy too.

- Reject credentials, ports, fragments, IP literals, IDN or local hosts, encoded escapes, dot segments, backslashes, path doubles and query parameters except the single YouTube `v` parameter.
- Generic trusted source hosts must be DNS names with at least two labels and each label at most 63 ASCII characters. URL validation says nothing about reachability.

| Kind | Canonical URL |
| --- | --- |
| `youtube_video` | `https://www.youtube.com/watch?v=<11 URL-safe characters>` |
| `twitch_video`, `twitch_clip` | `https://www.twitch.tv/videos/<digits>` or `https://clips.twitch.tv/<slug>`, respectively |
| `steam_app`, `steam_quote`, `official_quote_check` | `https://store.steampowered.com/app/<positive-app-id>/` for the relevant game |
| `igdb_game` | `https://www.igdb.com/games/<slug>` |
| `creator_about` | `https://www.youtube.com/@<handle>/about` or `https://www.youtube.com/channel/<channel-id>/about` |
| `community_thread`, `community_rules` | `https://www.reddit.com/r/<name>/comments/<postid>/<slug>/` or `https://www.reddit.com/r/<name>/about/rules/`, respectively, with the same community name |
| `outlet_article`, `submissions`, `identity`, `title_check` | Exact non-root path on a trusted source host, using only segments of ASCII letters, digits, dot, underscore or hyphen. An optional trailing slash is allowed. |

- Use nonempty ASCII letters, digits, underscores or hyphens for slugs, handles and path identifiers other than the generic path rule. Twitch video and Steam numeric paths additionally reject leading zero.
- For immutable video or clip proofs, the canonical URL identifies one proof across the page. A repeated relation does not create another video.
- Steam quote and app proofs may refer to the same store page. Keep captured revisions for a proof separate.

### Source and proof kind rules

Source and proof kind are separate:

- YouTube videos may be captured from `youtube`, `youtube_serp` or an authorized owner submission.
- Twitch links may be captured from `twitch` or `owner`.
- Steam app and quote proofs use `steam` or `owner`.
- An `official_quote_check` is a separate check-only observation and uses only `steam`.
- A `title_check` is a check-only observation of a title search and uses the authorized check source. It is never emitted as a coverage proof.
- IGDB game links use `igdb` or `owner`.
- Reddit links and outlet articles use `google_serp` or `owner`.
- Contact and identity links use `owner` or `google_serp`.
- `owner` uses `first_party`. Other real sources use `provider`.
- `synthetic` is accepted only for eligible fixture source records in a test fixture context and follows the same URL shapes and exact approval rules. Official quote checks still require `steam` and the exact target's official store URL. Fixture Steam links have invented app IDs and are never fetched.
- No raw descriptions, press excerpts, secrets or email addresses belong in these records. Contact evidence is a verified About or submissions URL, or `null` with a named missing reason.

### Entities and aliases

- An entity name is usable only when its exact entity approval matches and its `provenance_id` points to the approved, usable observation supporting the exact identity. When provenance is absent, omit that entity.
- An alias requires its exact approved evidence observation, the two approved entity revisions of the same kind, distinct IDs and a direct link to its canonical entity. No alias chains or cycles.
- An eligible alias resolves into the canonical ID, preserving separate evidence relations. Both original and canonical entities need current usable provenance. Names alone never merge.
- A current opt-out hides the affected ID and its proofs from every audience. If either side of an independently approved alias pair is hidden, hide both, along with any other independently approved aliases of that canonical ID. This applies even before the alias's review date. A submitted, unapproved alias can't link two entries for hiding.

### Relations and checks

- Relations require an existing proof, entity and exact game in the envelope. Confirmed relations need a review date at or before `as_of`, a matching exact relation approval, the named usable observation and compatible kinds:
  - `target_coverage` uses a dated YouTube video, Twitch video or clip, or outlet article for the exact target.
  - `target_quote` uses the exact Steam target store URL and an outlet or creator. A quote with no publication date uses its observed date as evidence that it appeared on the store, and supplies no video proof.
  - `comp_coverage` uses the same dated medium kinds as title coverage, for an eligible comparable.
  - Community relations use the exact target, the exact vetted review and its approved dated thread and separately verified rules link in the same community. The rule link is dated by observation when no publication date applies.
  - A note belongs only to its confirmed exact-game relation.
- Allowed, verified target evidence takes precedence over comp evidence.
- To enter `net_new`, a creator or outlet also needs at least one eligible comparable proof and both latest checks for the same entity, target and entity `source_scope` (`title_coverage` and `official_quotes`). Both checks must be `complete_clear`, historically known, exactly approved and currently usable:
  - A completed title-coverage check refers to a usable `title_check` observation from its named source.
  - An official quote check uses source `steam` on both the check and the capture, and a usable `official_quote_check` proof whose URL is `https://store.steampowered.com/app/<target_app_id>/`. A clear quote check means the official page was inspected and no qualifying quote was found (no actual quote is needed for that result). Prior coverage from a qualifying quote uses the separate `target_quote` relation, and a check-only link cannot stand in for it.
  - An unrelated source, another game's official page or an incomplete check cannot clear the target.
  - The latest check is by `checked_at`, then ASCII check ID ascending on a tie. An incomplete, covered, expired or ineligible latest check never grants clearance.
  - A newer detached check effective by `as_of` also blocks earlier clearance when the submitted page omits it.
  - Alias checks apply after alias resolution only when their scope matches the canonical entity.
- A verified target proof can place an entity in already covered before either check completes. When the page leaves out the exact relation or proof for currently permitted target coverage, an eligible detached approval still blocks new creator targets. If the entity would otherwise be a new target, leave it unresolved with empty evidence and keep the omitted proof and relation out of every output.
- Vetted community entries follow the separate rules-link review. Outlets cannot use video or Twitch proof as outlet article evidence, and creator video proof cannot be inferred from a press quote.

## Output and ordering

### Target verification and title status

- A target needs a usable Steam app proof for its app ID to set output `target.verification` to `verified`. Title status is separate.
- A submitted non-null title must name `title_provenance`. A null title has null provenance.
- A user-supplied title uses origin `user_supplied` and null evidence. An exact trusted approval of that label outputs the title with `title_status: unverified`, even when the app has verified proof.
- Provider origin uses the exact observation of a Steam app proof from source `steam` for the target's own official store URL. The exact title, provenance and observation need independent approval and current permission. Without them, output keeps only the trusted app ID for the title identity, with `title: null` and `title_status: withheld`. An eligible provider title has `title_status: verified`. Never fall back to the submitted provider label after a revocation.
- With an unverified target, output uses status `unresolved`, clears the target proof and emits no entries, proof links or confirmed comps.
- For a verified target, status is `complete` if there are at least three eligible comps and no visible unresolved entries, and `incomplete` otherwise. This says nothing about the completeness of future provider scans.
- The presentation targets are 10 to 20 new creators and 5 to 10 vetted communities. Show evidence shortfalls without padding.

### Bucket classification and suppression

- Classify each eligible canonical entity once. Highest precedence is `already_covered` with its exact-target evidence, then `net_new` with its eligible comp evidence, or `vetted_community` with paired thread and rules evidence.
- Otherwise use `unresolved` with empty evidence and reason `missing_target_checks` if a comparable proof exists, `no_comparable_proof` for a creator or outlet without one, or `community_not_vetted` for a community.
- An unresolved entry uses `null` contact and missing reason `not_permitted`. Resolved entries show a contact URL only with its exact approved, usable observation, or the supplied missing reason if no contact was supplied, or `not_permitted` if the supplied contact evidence is withheld.
- A proof hidden by an opt-out (`suppressed_proofs`) never appears. An entry hidden by entity ID (`suppressed_entities`) never appears, either as a result or as a placeholder.

### Sorting and receipts

- Emit only the output fields specified in the schema. Include top-level proofs only for the exposed target proof and emitted relation references.
- Keep evidence sorted by `proof_id`, `game_app_id`, then `kind`, as ASCII. After alias resolution duplicate identical evidence rows coalesce. If one exact proof, canonical entity, game and kind have different confirmed fit notes, reject the conflict.
- Sort entries by the precedence above with `unresolved` last, then ASCII entity ID. Sort confirmed comps by ASCII app ID and proofs by ASCII proof ID.
- Output excludes owner scope in v1.
- Receipts only contain the amount and distinct quota units unless both current policy and detached context explicitly permit that exact opaque ID for the audience. That permission governs disclosure of the ID, and neither validates the recorded amount nor certifies spend.
- Only receipts known by `as_of` and permitted now may appear. Sort receipts by internal ASCII ID before applying the projection.
- `unknown` amount uses `null` micros and may have `null` currency. Other bases require a non-negative safe integer count of micros and a three-letter uppercase ISO currency code in the detached `currency_codes` list. The application supplies applicable current or historical codes from the [ISO 4217 maintenance agency](https://www.six-group.com/en/products-services/financial-information/market-reference-data/data-standards.html) register. This v1 performs no exchange conversion.
- `spend_status` is `recorded` when at least one projected receipt has a known amount, including confirmed zero, and `unknown` otherwise. A projection supplies no aggregate and cannot pass the live cost gate.

### Validation errors

Reject duplicate primary IDs or keys, conflicting proof identity, invalid cross-references and contradictory semantics. Distinct entities sharing a display name remain legal. Stable public errors never echo data:

- `invalid_input`: invalid envelope bytes, shape, bounds or semantic data
- `invalid_context`: malformed trusted controls
- `scope_denied`: valid envelope outside the trusted owner, target or audience grant

## Exact fixture and format interfaces

### Fixture file shapes and projector boundary

- Use two UTF-8 JSON files.
- The case file shape is `{"cases":[{"id":"case-name","envelope":{},"context":{},"shuffle":false}]}`. Each case has one envelope object and one separate context object. For a negative case with malformed JSON text or duplicate keys, use one `envelope_text` string in place of `envelope`.
- Tests generate malformed UTF-8 and exact or over-limit raw byte inputs separately. `shuffle:true` also reruns the case with every record array in envelope and context reversed. Schema tests check selected shape mutants directly and the test-only checker rejects unsupported schema keywords. Projectors do not load either fixture file.
- The independent expected file shape is `{"cases":[{"id":"case-name","json":"...","csv":null,"markdown":null}]}` for accepted cases, with one `{"id":"case-name","error":"invalid_input"}` entry for a rejected case. Expected JSON, CSV and Markdown are literal text strings rather than serialized projector output.
- Both runtimes call the same boundary: TypeScript `projectDossier(envelope: Uint8Array, context: unknown)` and Python `project_dossier(envelope: bytes, context: object)`. Both return `{"json":string,"csv":string|null,"markdown":string|null}` on success, or `{"error":code}` on failure. The runtime adapters own text encoding and fixture file access.

### JSON, CSV and Markdown formats

- **JSON:** lexicographically sorted object keys, no optional whitespace, UTF-8 Unicode literals and one final LF. Use JSON's required escaping for quotes and backslashes, and serialize numbers as base-10 integers.
- **CSV and Markdown gate:** exist only for the explicit `export` audience. Both omit all receipt IDs and owner metadata, and both use the entry and evidence order from JSON.
- **CSV:** fixed header `bucket,id,kind,name,reason,contact_url,contact_missing_reason,proof_id,game_app_id,relation,proof_url,fit_note`, with all headers and fields double quoted. Double interior quotes. Emit one row per entry or evidence relation, or one row with empty evidence fields for an entry with no relation. Missing cells are empty strings. Prefix a single apostrophe if a cell begins, after leading Unicode whitespace, with `=`, `+`, `-` or `@`. Use LF line endings including after the last line.
- **Markdown:**
  - Start with `# <title>`, or `# Steam AppID <app_id>` when title is withheld.
  - Add one blank line followed by `Steam AppID <app_id> | <status> | <as_of>`.
  - Include only nonempty sections, putting one blank line before each section heading and one after the heading, using `## Already Covered (Re-engage at Launch)`, `## New creators to pitch`, `## Vetted Public Communities` and `## Unresolved` in that order.
  - Each entry is `- <name> (<id>)`, then the suffix ` | <reason>` if present, then ` | Contact <URL>` or ` | Contact <missing reason>` if applicable.
  - Evidence lines indent two spaces before `- <relation> | <game_app_id> | <URL>`, then ` | <fit note>` when present. Surround actual URL values with literal angle brackets.
  - For free text in title, name and fit note, write only ASCII letters, digits, ordinary spaces and non-ASCII Unicode scalars directly. Encode every other ASCII scalar as a decimal HTML character reference, including ampersands and HTML brackets.
  - After the last content line, end with exactly one LF and no additional blank line. An empty dossier ends after the status line.

### Unverified reference fixture

`Barty's Adventure` is the unverified user-provided case with app ID `3205260`. Its independent approval is for an unverified user-supplied label. With that exact title and ID, no verified proof and unknown spend, the result is unresolved, with no asserted leads, source URLs or measured cost pass. The invented title, quote and outlet cases exercise routing separately. These fixtures do not validate a live game, campaign or benchmark.

## Run the offline checks

From the repository root, run these two commands. Use **Node 24+** (or pass `--experimental-strip-types` on **Node 22**, for example `node --experimental-strip-types --test ...`) and **Python 3.10 or later**. Check `node --version`, and if another Node version comes first on your path, call the right one by its full path.

```text
node --test shared/dossier/schema-subset.test.mjs shared/dossier/projector.test.mjs
python -I -B -m unittest discover -s oss/gamecrowds/tests -p test_dossier_contract.py -v
```

- On Node 22:

```text
node --experimental-strip-types --test shared/dossier/schema-subset.test.mjs shared/dossier/projector.test.mjs
```

Node resolves fixtures relative to the test module. Python resolves the root relative to the test file and loads the exact `oss/gamecrowds/src/gamecrowds/dossier.py` module. For a replay from another working directory, pass absolute test file paths to Node and an absolute tests directory to Python with `-s`. Neither runner uses an installed package fallback.

The package source archive carries copies of `schema.json`, `cases.synthetic.json` and `expected.synthetic.json` in `tests/dossier-v1/`. `oss/gamecrowds/tools/release.py stage` copies them from this folder and checks each file against the SHA-256 hashes pinned in the release tool, before and after copying. The wheel holds only the Python module, with no fixture files.

Fixtures for the approval boundary include changed URL and unchanged-URL revision swaps, exact reapproval of the new proof and relation, relation target or entity rebinding, alias evidence and pair rebinding, forged community or completed check status, provider title revocation, and other-game or unrelated-source quote checks. Include a success case for clear inspection of the exact official Steam page with no quote.
