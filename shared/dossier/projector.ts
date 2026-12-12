type Row = Record<string, any>;
type Result = {json: string; csv: string | null; markdown: string | null} | {error: string};
type Shape = [string, ...any[]];

// Input shape guards compiled from schema.json. The parity test checks the source table.
const shapes: Record<string, Shape> = /* shape-start */ {
  "alias": ["obj", {
    "alias_id": ["ref", "id"],
    "canonical_id": ["ref", "id"],
    "evidence_id": ["ref", "id"],
    "reviewed_at": ["ref", "utc"],
    "evidence_observation_id": ["ref", "id"]
  }],
  "aliasApproval": ["obj", {
    "approved_at": ["ref", "utc"],
    "alias": ["ref", "alias"],
    "alias_provenance_observation_id": ["ref", "id"],
    "canonical_provenance_observation_id": ["ref", "id"]
  }],
  "amount": ["obj", {
    "basis": ["enum", ["estimated", "reserved", "confirmed", "unknown"]],
    "currency": ["one", [["ref", "currency"], ["null"]]],
    "micros": ["one", [["int", 0, 9007199254740991], ["null"]]],
    "observed_at": ["ref", "utc"]
  }],
  "appId": ["str", 1, 10, "^[1-9][0-9]{0,9}$"],
  "audience": ["enum", ["private", "share", "public", "export"]],
  "capture": ["obj", {
    "id": ["ref", "id"],
    "proof_id": ["ref", "id"],
    "captured_at": ["ref", "utc"],
    "source": ["ref", "source"],
    "policy": ["ref", "policyRef"],
    "rights_basis": ["ref", "id"],
    "data_class": ["enum", ["first_party", "provider"]],
    "allowed": ["ref", "operations"],
    "outcome": ["enum", ["complete", "partial", "failed"]]
  }],
  "check": ["obj", {
    "id": ["ref", "id"],
    "entity_id": ["ref", "id"],
    "target_app_id": ["ref", "appId"],
    "source_scope": ["ref", "id"],
    "kind": ["enum", ["title_coverage", "official_quotes"]],
    "status": ["enum", ["complete_clear", "complete_covered", "incomplete"]],
    "checked_at": ["ref", "utc"],
    "expires_at": ["one", [["ref", "utc"], ["null"]]],
    "source": ["ref", "source"],
    "policy": ["ref", "policyRef"],
    "rights_basis": ["ref", "id"],
    "allowed": ["ref", "operations"],
    "evidence": ["one", [["ref", "evidenceRef"], ["null"]]]
  }],
  "checkApproval": ["obj", {
    "approved_at": ["ref", "utc"],
    "check": ["ref", "check"],
    "entity_provenance_observation_id": ["ref", "id"]
  }],
  "communityApproval": ["obj", {
    "approved_at": ["ref", "utc"],
    "review": ["ref", "communityReview"],
    "entity_provenance_observation_id": ["ref", "id"],
    "thread": ["ref", "evidenceRef"],
    "rules": ["ref", "evidenceRef"]
  }],
  "communityReview": ["obj", {
    "entity_id": ["ref", "id"],
    "decision": ["enum", ["vetted", "pending", "rejected"]],
    "reviewed_at": ["ref", "utc"]
  }],
  "comparable": ["obj", {
    "app_id": ["ref", "appId"],
    "title": ["str", 1, 200, null],
    "kind": ["enum", ["base", "demo"]],
    "base_app_id": ["one", [["ref", "appId"], ["null"]]],
    "review": ["enum", ["pending", "confirmed", "rejected"]],
    "demo_status": ["enum", ["active", "recent", "unknown", "not_applicable"]],
    "evidence_ids": ["array", 16, true, ["ref", "id"]]
  }],
  "comparableApproval": ["obj", {
    "approved_at": ["ref", "utc"],
    "comparable": ["ref", "comparable"],
    "evidence": ["array", 16, false, ["ref", "evidenceRef"]]
  }],
  "contactReason": ["enum", ["not_found", "unchecked", "not_permitted", "not_applicable"]],
  "context": ["obj", {
    "schema_version": ["enum", [1]],
    "owner_scope": ["ref", "id"],
    "target_app_id": ["ref", "appId"],
    "now": ["ref", "utc"],
    "usage": ["enum", ["normal", "synthetic"]],
    "audiences": ["array", 4, true, ["ref", "audience"]],
    "policies": ["array", 128, false, ["ref", "currentPolicy"]],
    "suppressed_entities": ["array", 512, true, ["ref", "id"]],
    "suppressed_proofs": ["array", 512, true, ["ref", "id"]],
    "authorized_receipt_ids": ["array", 64, true, ["ref", "id"]],
    "currency_codes": ["array", 256, true, ["ref", "currency"]],
    "target_title_approval": ["one", [["ref", "targetTitleApproval"], ["null"]]],
    "proof_approvals": ["array", 512, false, ["ref", "proofApproval"]],
    "entity_approvals": ["array", 100, false, ["ref", "entityApproval"]],
    "comparable_approvals": ["array", 5, false, ["ref", "comparableApproval"]],
    "relation_approvals": ["array", 512, false, ["ref", "relationApproval"]],
    "alias_approvals": ["array", 100, false, ["ref", "aliasApproval"]],
    "community_approvals": ["array", 100, false, ["ref", "communityApproval"]],
    "check_approvals": ["array", 512, false, ["ref", "checkApproval"]]
  }],
  "currency": ["str", 1, 3, "^[A-Z]{3}$"],
  "currentPolicy": ["obj", {
    "id": ["ref", "id"],
    "version": ["int", 1, 2147483647],
    "source": ["ref", "source"],
    "rights_basis": ["ref", "id"],
    "data_class": ["enum", ["first_party", "provider"]],
    "active": ["bool"],
    "allowed": ["ref", "operations"],
    "audiences": ["array", 4, true, ["ref", "audience"]],
    "hosts": ["array", 32, true, ["ref", "host"]],
    "receipt_id_audiences": ["array", 4, true, ["ref", "audience"]]
  }],
  "date": ["one", [["obj", {"precision": ["enum", ["day"]], "value": ["ref", "day"], "missing_reason": ["null"]}], ["obj", {"precision": ["enum", ["second"]], "value": ["ref", "utc"], "missing_reason": ["null"]}], ["obj", {"precision": ["enum", ["unknown"]], "value": ["null"], "missing_reason": ["enum", ["not_reported", "unchecked", "unavailable", "not_applicable"]]}]]],
  "day": ["str", 1, 10, "^[0-9]{4}-[0-9]{2}-[0-9]{2}$"],
  "entity": ["obj", {
    "id": ["ref", "id"],
    "kind": ["ref", "entityKind"],
    "name": ["str", 1, 200, null],
    "source_scope": ["ref", "id"],
    "provenance_id": ["one", [["ref", "id"], ["null"]]],
    "contact_id": ["one", [["ref", "id"], ["null"]]],
    "contact_missing_reason": ["one", [["ref", "contactReason"], ["null"]]]
  }],
  "entityApproval": ["obj", {
    "approved_at": ["ref", "utc"],
    "entity": ["ref", "entity"],
    "provenance_observation_id": ["ref", "id"],
    "contact_observation_id": ["one", [["ref", "id"], ["null"]]]
  }],
  "entityKind": ["enum", ["creator", "outlet", "community"]],
  "envelope": ["obj", {
    "schema_version": ["enum", [1]],
    "audience": ["ref", "audience"],
    "owner_scope": ["ref", "id"],
    "request_kind": ["enum", ["steam_url", "steam_app_id", "manual_comps"]],
    "input_url": ["one", [["ref", "uri"], ["null"]]],
    "target": ["ref", "target"],
    "as_of": ["ref", "utc"],
    "comparables": ["array", 5, false, ["ref", "comparable"]],
    "entities": ["array", 100, false, ["ref", "entity"]],
    "aliases": ["array", 100, false, ["ref", "alias"]],
    "captures": ["array", 512, false, ["ref", "capture"]],
    "observations": ["array", 512, false, ["ref", "observation"]],
    "proofs": ["array", 256, false, ["ref", "proof"]],
    "relations": ["array", 512, false, ["ref", "relation"]],
    "checks": ["array", 512, false, ["ref", "check"]],
    "community_reviews": ["array", 100, false, ["ref", "communityReview"]],
    "receipts": ["array", 64, false, ["ref", "receipt"]]
  }],
  "evidenceRef": ["obj", {
    "proof_id": ["ref", "id"],
    "observation_id": ["ref", "id"]
  }],
  "fitNote": ["str", 1, 200, null],
  "host": ["str", 1, 253, "^[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?$"],
  "id": ["str", 1, 121, "^[a-z][a-z0-9_]{0,23}:[A-Za-z0-9][A-Za-z0-9._-]{0,95}$"],
  "observation": ["obj", {
    "id": ["ref", "id"],
    "capture_id": ["ref", "id"],
    "payload_version": ["int", 1, 2147483647],
    "status": ["enum", ["verified", "unverified", "unavailable"]],
    "observed_at": ["ref", "utc"],
    "published": ["ref", "date"],
    "verified_at": ["one", [["ref", "utc"], ["null"]]],
    "expires_at": ["one", [["ref", "utc"], ["null"]]],
    "url": ["one", [["ref", "uri"], ["null"]]]
  }],
  "operations": ["obj", {
    "capture": ["bool"],
    "retain": ["bool"],
    "display": ["bool"],
    "export": ["bool"]
  }],
  "policyRef": ["obj", {
    "id": ["ref", "id"],
    "version": ["int", 1, 2147483647]
  }],
  "proof": ["obj", {
    "id": ["ref", "id"],
    "kind": ["ref", "proofKind"]
  }],
  "proofApproval": ["obj", {
    "approved_at": ["ref", "utc"],
    "proof": ["ref", "proof"],
    "capture": ["ref", "capture"],
    "observation": ["ref", "observation"]
  }],
  "proofKind": ["enum", ["youtube_video", "twitch_clip", "twitch_video", "steam_quote", "outlet_article", "community_thread", "community_rules", "creator_about", "submissions", "steam_app", "igdb_game", "identity", "title_check", "official_quote_check"]],
  "receipt": ["obj", {
    "id": ["ref", "id"],
    "source": ["ref", "source"],
    "policy": ["ref", "policyRef"],
    "rights_basis": ["ref", "id"],
    "data_class": ["enum", ["first_party", "provider"]],
    "allowed": ["ref", "operations"],
    "expires_at": ["one", [["ref", "utc"], ["null"]]],
    "amount": ["ref", "amount"],
    "quota_units": ["one", [["int", 0, 9007199254740991], ["null"]]]
  }],
  "relation": ["obj", {
    "id": ["ref", "id"],
    "proof_id": ["ref", "id"],
    "entity_id": ["ref", "id"],
    "game_app_id": ["ref", "appId"],
    "kind": ["enum", ["comp_coverage", "target_coverage", "target_quote", "community_thread", "community_rules"]],
    "decision": ["enum", ["confirmed", "unresolved", "rejected"]],
    "reviewed_at": ["one", [["ref", "utc"], ["null"]]],
    "fit_note": ["one", [["ref", "fitNote"], ["null"]]],
    "observation_id": ["ref", "id"]
  }],
  "relationApproval": ["obj", {
    "approved_at": ["ref", "utc"],
    "relation": ["ref", "relation"],
    "entity_provenance_observation_id": ["ref", "id"]
  }],
  "source": ["enum", ["steam", "igdb", "youtube", "twitch", "youtube_serp", "google_serp", "owner", "synthetic"]],
  "target": ["obj", {
    "app_id": ["ref", "appId"],
    "title": ["one", [["str", 1, 200, null], ["null"]]],
    "verification": ["enum", ["unverified", "verified"]],
    "proof_id": ["one", [["ref", "id"], ["null"]]],
    "title_provenance": ["one", [["ref", "titleProvenance"], ["null"]]]
  }],
  "targetTitleApproval": ["obj", {
    "approved_at": ["ref", "utc"],
    "app_id": ["ref", "appId"],
    "title": ["str", 1, 200, null],
    "provenance": ["ref", "titleProvenance"]
  }],
  "titleProvenance": ["obj", {
    "origin": ["enum", ["user_supplied", "provider"]],
    "evidence": ["one", [["ref", "evidenceRef"], ["null"]]]
  }],
  "uri": ["str", 1, 2048, "^https://[!-~]+$"],
  "utc": ["str", 1, 20, "^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$"]
} /* shape-end */;

const firstParty = new Set(['owner']);
const videos = new Set(['youtube_video', 'twitch_video', 'twitch_clip']);
const bucketLabels = {
  already_covered: 'Already Covered (Re-engage at Launch)',
  net_new: 'New creators to pitch',
  vetted_community: 'Vetted Public Communities',
  unresolved: 'Unresolved',
};
const MAX_PAGE = 262144;
class Invalid extends Error {}

function need(condition: unknown): asserts condition {
  if (!condition) throw new Invalid();
}

function publicText(value: string): void {
  need(!/[A-Za-z0-9.!#$%&'*+\/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}/.test(value));
}

function sorted(items: string[]): string[] {
  return items.sort(compare);
}

function compare(left: string, right: string): number {
  return left < right ? -1 : left > right ? 1 : 0;
}

function plain(value: unknown): value is Row {
  return value !== null && typeof value === 'object' && Object.getPrototypeOf(value) === Object.prototype;
}

function cleanText(value: string): boolean {
  return !/[\u0000-\u001f\u007f-\u009f\ud800-\udfff]/u.test(value);
}

function shape(value: any, rule: Shape): boolean {
  const [kind, a, b, c] = rule;
  switch (kind) {
    case 'ref': return shape(value, shapes[a]);
    case 'one': return a.some((alternative: Shape) => shape(value, alternative));
    case 'enum': return a.includes(value);
    case 'bool': return typeof value === 'boolean';
    case 'null': return value === null;
    case 'int': return Number.isSafeInteger(value) && value >= a && value <= b;
    case 'str': {
      if (typeof value !== 'string' || !cleanText(value)) return false;
      const length = [...value].length;
      return length >= a && length <= b && (!c || new RegExp(c, 'u').test(value));
    }
    case 'array':
      return Array.isArray(value) && value.length <= a && (!b || new Set(value).size === value.length)
        && Array.from(value).every((item) => shape(item, c));
    case 'obj':
      return plain(value) && Object.keys(value).length === Object.keys(a).length
        && Object.entries(a).every(([field, check]) => Object.hasOwn(value, field) && shape(value[field], check as Shape));
    default: throw new Error('Unknown compiled shape');
  }
}

function parseEnvelope(bytes: Uint8Array): unknown {
  need(bytes instanceof Uint8Array && bytes.byteLength <= MAX_PAGE);
  const data = new TextDecoder('utf-8', {fatal: true, ignoreBOM: true}).decode(bytes);
  const levels: (Set<string> | null)[] = [];
  const number = /-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?/y;
  // JSON.parse owns grammar. Scan the raw page to bound nesting and preserve duplicate-key rejection.
  let offset = 0;
  while (offset < data.length) {
    const char = data[offset++];
    if (char === '{' || char === '[') {
      levels.push(char === '{' ? new Set() : null);
      need(levels.length <= 16);
    } else if (char === '}' || char === ']') {
      levels.pop();
    } else if (char === '"') {
      const start = offset - 1;
      while (offset < data.length) {
        const current = data[offset++];
        if (current === '"') break;
        if (current === '\\') offset++;
      }
      const keys = levels.at(-1);
      let following = offset;
      while (following < data.length && ' \t\r\n'.includes(data[following])) following++;
      if (keys && data[following] === ':') {
        const key = JSON.parse(data.slice(start, offset));
        need(!keys.has(key));
        keys.add(key);
      }
    } else if (char === '-' || char >= '0' && char <= '9') {
      number.lastIndex = offset - 1;
      const token = number.exec(data);
      if (token) {
        checkIntegerToken(token[0]);
        offset = number.lastIndex;
      }
    }
  }
  return JSON.parse(data);
}

function checkIntegerToken(token: string): void {
  if (!/[.eE]/.test(token)) return;
  const [coefficient, exponent = '0'] = token.split(/[eE]/);
  const [whole, fraction = ''] = coefficient.replace(/^-/, '').split('.');
  const digits = (whole + fraction).replace(/^0+/, '');
  if (!digits) return;
  const shift = Number(exponent) - fraction.length;
  const trailingZeros = digits.length - digits.replace(/0+$/, '').length;
  need(shift >= -trailingZeros && digits.length + shift <= 16);
}

function iso(value: any): void {
  if (value === null) return;
  const day = value.slice(0, 10);
  const parsed = new Date(day + 'T00:00:00Z');
  need(!day.startsWith('0000') && Number.isFinite(parsed.getTime()) && parsed.toISOString().slice(0, 10) === day);
  if (value.length > 10) {
    const date = new Date(value);
    need(Number.isFinite(date.getTime()) && date.toISOString().replace('.000Z', 'Z') === value);
  }
}

function publicationAvailable(published: Row, asOf: string): boolean {
  if (published.precision === 'unknown') return true;
  return published.precision === 'day' ? published.value < asOf.slice(0, 10) : published.value <= asOf;
}

function appId(app: string): void {
  need(Number(app) <= 4294967295);
}

function index(rows: Row[], key: string): Map<string, Row> {
  const result = new Map<string, Row>();
  for (const row of rows) {
    need(!result.has(row[key]));
    result.set(row[key], row);
  }
  return result;
}

function required(rows: Map<string, Row>, key: string): Row {
  const row = rows.get(key);
  need(row);
  return row;
}

function expire(start: string, expiry: string | null, requiredExpiry: boolean): void {
  iso(expiry);
  need(expiry === null ? !requiredExpiry : expiry > start);
}

function steam(id: string): string {
  return 'https://store.steampowered.com/app/' + id + '/';
}

function urlHost(url: string, kind: string): string {
  const match = /^https:\/\/([a-z0-9.-]+)(\/[^#%\\]*)$/.exec(url);
  need(match);
  const [, host, path] = match;
  const labels = host.split('.');
  need(labels.length >= 2 && /^[a-z][a-z0-9-]*$/.test(labels.at(-1)!)
    && labels.every((part) => /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(part))
    && !labels.some((part) => part.startsWith('xn--'))
    && !['localhost', 'local', 'internal', 'lan', 'onion'].includes(labels.at(-1)!)
    && !path.includes('//') && !path.split('/').some((part) => ['.', '..'].includes(part)));
  const exact: Record<string, [string, RegExp]> = {
    youtube_video: ['www.youtube.com', /^\/watch\?v=[A-Za-z0-9_-]{11}$/],
    twitch_video: ['www.twitch.tv', /^\/videos\/[1-9][0-9]*$/],
    twitch_clip: ['clips.twitch.tv', /^\/[A-Za-z0-9_-]+$/],
    steam_app: ['store.steampowered.com', /^\/app\/[1-9][0-9]{0,9}\/$/],
    steam_quote: ['store.steampowered.com', /^\/app\/[1-9][0-9]{0,9}\/$/],
    official_quote_check: ['store.steampowered.com', /^\/app\/[1-9][0-9]{0,9}\/$/],
    igdb_game: ['www.igdb.com', /^\/games\/[A-Za-z0-9_-]+$/],
    creator_about: ['www.youtube.com', /^\/(?:@[A-Za-z0-9_-]+|channel\/[A-Za-z0-9_-]+)\/about$/],
    community_thread: ['www.reddit.com', /^\/r\/[A-Za-z0-9_-]+\/comments\/[A-Za-z0-9_-]+\/[A-Za-z0-9_-]+\/$/],
    community_rules: ['www.reddit.com', /^\/r\/[A-Za-z0-9_-]+\/about\/rules\/$/],
  };
  const fixed = exact[kind];
  need(fixed ? host === fixed[0] && fixed[1].test(path) : /^(?:\/[A-Za-z0-9._-]+)+\/?$/.test(path));
  if (['steam_app', 'steam_quote', 'official_quote_check'].includes(kind)) appId(path.split('/')[2]);
  return host;
}

function permittedSource(kind: string, source: string): boolean {
  if (kind === 'official_quote_check') return source === 'steam';
  if (kind === 'title_check' || source === 'synthetic') return true;
  if (source === 'owner') return true;
  const allowed: Record<string, string[]> = {
    youtube_video: ['youtube', 'youtube_serp'],
    twitch_video: ['twitch'], twitch_clip: ['twitch'],
    steam_app: ['steam'], steam_quote: ['steam'],
    igdb_game: ['igdb'], community_thread: ['google_serp'], community_rules: ['google_serp'],
    outlet_article: ['google_serp'], creator_about: ['google_serp'], submissions: ['google_serp'], identity: ['google_serp'],
  };
  return allowed[kind].includes(source);
}

function sourceClass(source: string, asserted: string): string {
  if (source === 'synthetic') return asserted;
  return firstParty.has(source) ? 'first_party' : 'provider';
}

function permissions(env: Row, ctx: Row, policies: Map<string, Row>) {
  const versions = new Map<string, string>();
  return (item: Row): Row | undefined => {
    const policy = policies.get(item.policy.id);
    const dataClass = item.data_class ?? sourceClass(item.source, policy?.data_class ?? 'provider');
    need(dataClass === sourceClass(item.source, dataClass) && (item.source !== 'synthetic' || ctx.usage === 'synthetic'));
    const version = item.policy.id + ':' + item.policy.version;
    const profile = JSON.stringify([item.source, item.rights_basis, dataClass]);
    need(!versions.has(version) || versions.get(version) === profile);
    versions.set(version, profile);
    if (!policy || policy.version !== item.policy.version) return undefined;
    need(item.source === policy.source && item.rights_basis === policy.rights_basis && dataClass === policy.data_class);
    const operations = env.audience === 'private' ? ['capture', 'retain', 'display'] : ['capture', 'retain', 'display', 'export'];
    return policy.active && policy.audiences.includes(env.audience)
      && operations.every((key) => item.allowed[key] && policy.allowed[key]) ? policy : undefined;
  };
}

function selectProofs(env: Row, ctx: Row, proofs: Map<string, Row>, allow: ReturnType<typeof permissions>,
  suppressed: Set<string>, approvals: Map<string, Row>): Map<string, Row> {
  const captures = index(env.captures, 'id');
  const historic = new Map<string, Row[]>();
  const capturePolicies = new Map<string, Row | undefined>();
  for (const item of captures.values()) {
    const proof = required(proofs, item.proof_id);
    iso(item.captured_at);
    need(permittedSource(proof.kind, item.source));
    capturePolicies.set(item.id, allow(item));
  }
  const immutable = new Map<string, string>();
  for (const item of index(env.observations, 'id').values()) {
    const capture = required(captures, item.capture_id);
    const proof = required(proofs, capture.proof_id);
    iso(item.observed_at);
    iso(item.verified_at);
    iso(item.published.value);
    need(capture.captured_at <= item.observed_at);
    need(item.status !== 'verified' || (item.url !== null && item.verified_at !== null && capture.outcome === 'complete'));
    need(item.verified_at === null || (item.status === 'verified' && item.observed_at <= item.verified_at));
    expire(item.verified_at ?? item.observed_at, item.expires_at, capture.data_class === 'provider');
    if (item.url !== null) {
      urlHost(item.url, proof.kind);
      if (videos.has(proof.kind)) {
        const previous = immutable.get(item.url);
        need(!previous || previous === proof.id);
        immutable.set(item.url, proof.id);
      }
    }
    const entries = historic.get(proof.id) ?? [];
    entries.push(item);
    historic.set(proof.id, entries);
  }
  const latestTrustedVersion = new Map<string, number>();
  for (const tuple of approvals.values()) {
    const {proof, capture, observation} = tuple;
    if (tuple.approved_at <= env.as_of && capture.outcome === 'complete' && observation.observed_at <= env.as_of) {
      latestTrustedVersion.set(proof.id, Math.max(observation.payload_version, latestTrustedVersion.get(proof.id) ?? 0));
    }
  }
  const result = new Map<string, Row>();
  for (const [id, revisions] of historic) {
    revisions.sort((a, b) => a.payload_version - b.payload_version);
    let latest: Row | undefined;
    let previous: Row | undefined;
    const kind = required(proofs, id).kind;
    let fixedMedia: string | null = null;
    for (const revision of revisions) {
      need(!previous || (revision.payload_version > previous.payload_version && revision.observed_at >= previous.observed_at));
      previous = revision;
      if (videos.has(kind) && revision.url !== null) {
        need(!fixedMedia || fixedMedia === revision.url);
        fixedMedia = revision.url;
      }
      if (captures.get(revision.capture_id)!.outcome === 'complete' && revision.observed_at <= env.as_of) latest = revision;
    }
    if (!latest || latest.payload_version < (latestTrustedVersion.get(id) ?? 0)
      || suppressed.has(id) || latest.status !== 'verified' || latest.verified_at > env.as_of
      || (latest.expires_at !== null && latest.expires_at <= ctx.now) || !publicationAvailable(latest.published, env.as_of)) continue;
    const capture = captures.get(latest.capture_id)!;
    const approval = approvals.get(latest.id);
    if (!approval || approval.approved_at > env.as_of || !same(approval.proof, proofs.get(id))
      || !same(approval.capture, capture) || !same(approval.observation, latest)) continue;
    const policy = capturePolicies.get(latest.capture_id);
    if (!policy?.hosts.includes(urlHost(latest.url, kind))) continue;
    result.set(id, {id, kind, url: latest.url, published: latest.published, observed_at: latest.observed_at,
      verified_at: latest.verified_at, observation_id: latest.id, source: capture.source});
  }
  return result;
}

// Trusted coverage can only remove net-new eligibility. The public proof map stays submitted-only.
function detachedTargetBlocks(env: Row, ctx: Row, policies: Map<string, Row>, approvals: Approvals,
  approvedEntities: Map<string, Row>, canonicalIds: Map<string, string>, suppressed: Set<string>): Set<string> {
  const newest = new Map<string, number>();
  for (const tuple of approvals.proof.values()) {
    const {proof, capture, observation} = tuple;
    if (tuple.approved_at <= env.as_of && capture.outcome === 'complete' && observation.observed_at <= env.as_of) {
      newest.set(proof.id, Math.max(newest.get(proof.id) ?? 0, observation.payload_version));
    }
  }
  const blocks = new Set<string>();
  for (const tuple of approvals.relation.values()) {
    const row = tuple.relation;
    const canonical = canonicalIds.get(row.entity_id);
    const entityApproval = approvedEntities.get(row.entity_id);
    if (!canonical || !entityApproval || entityApproval.entity.kind === 'community'
      || tuple.approved_at > env.as_of || row.decision !== 'confirmed'
      || row.reviewed_at === null || row.reviewed_at > env.as_of || row.game_app_id !== env.target.app_id
      || tuple.entity_provenance_observation_id !== entityApproval.provenance_observation_id
      || !['target_coverage', 'target_quote'].includes(row.kind) || suppressed.has(row.proof_id)) continue;
    const media = approvals.proof.get(row.observation_id);
    if (!media || media.proof.id !== row.proof_id || media.approved_at > env.as_of
      || media.observation.payload_version !== newest.get(row.proof_id)) continue;
    if (eligibleDetachedCoverage(row, media, entityApproval.entity.kind, env.as_of, ctx.now,
      (capture) => permissions(env, ctx, policies)(capture))) blocks.add(canonical);
  }
  return blocks;
}

function eligibleDetachedCoverage(relation: Row, tuple: Row, entityKind: string, asOf: string, now: string,
  allow: ReturnType<typeof permissions>): boolean {
  const {proof, capture, observation} = tuple;
  if (capture.outcome !== 'complete' || observation.status !== 'verified' || observation.verified_at === null
    || observation.url === null || capture.captured_at > observation.observed_at
    || observation.observed_at > observation.verified_at || observation.verified_at > asOf
    || (observation.expires_at !== null && observation.expires_at <= now)
    || !publicationAvailable(observation.published, asOf)) return false;
  if (relation.kind === 'target_quote') {
    if (proof.kind !== 'steam_quote' || observation.url !== steam(relation.game_app_id)) return false;
  } else if (observation.published.precision === 'unknown'
    || (entityKind === 'outlet' ? proof.kind !== 'outlet_article' : !videos.has(proof.kind))) return false;
  try {
    if (!permittedSource(proof.kind, capture.source)) return false;
    expire(observation.verified_at, observation.expires_at, capture.data_class === 'provider');
    return allow(capture)?.hosts.includes(urlHost(observation.url, proof.kind)) === true;
  } catch (error) {
    if (error instanceof Invalid) return false;
    throw error;
  }
}

function projection(env: Row, ctx: Row, policies: Map<string, Row>, approvals: Approvals): Row {
  const target = env.target;
  appId(target.app_id);
  need((target.title === null) === (target.title_provenance === null));
  if (target.title !== null) {
    publicText(target.title);
    validProvenance(target.title_provenance);
  }
  iso(env.as_of);
  need(env.as_of <= ctx.now && (env.request_kind === 'steam_url' ? env.input_url === steam(target.app_id) : env.input_url === null));
  need((target.verification === 'verified') === (target.proof_id !== null));
  const allow = permissions(env, ctx, policies);
  const proofs = index(env.proofs, 'id');
  const comparables = index(env.comparables, 'app_id');
  const entities = index(env.entities, 'id');
  const aliases = index(env.aliases, 'alias_id');
  const communityReviews = index(env.community_reviews, 'entity_id');
  const [suppressedEntities, suppressedProofs] = suppression(ctx, approvals);

  function proofKind(id: string, kinds: string[]): void {
    need(kinds.includes(required(proofs, id).kind));
  }

  if (target.proof_id !== null) proofKind(target.proof_id, ['steam_app']);
  need(env.request_kind !== 'manual_comps' || comparables.size >= 3);
  for (const row of comparables.values()) {
    publicText(row.title);
    appId(row.app_id);
    need(row.app_id !== target.app_id);
    if (row.kind === 'base') need(row.base_app_id === null && row.demo_status === 'not_applicable');
    else {
      need(row.base_app_id !== null && row.base_app_id !== row.app_id && row.demo_status !== 'not_applicable');
      appId(row.base_app_id);
      need(!comparables.has(row.base_app_id) || comparables.get(row.base_app_id)!.kind === 'base');
    }
    for (const evidence of row.evidence_ids) proofKind(evidence, ['steam_app', 'igdb_game']);
  }
  for (const row of entities.values()) {
    publicText(row.name);
    need((row.contact_id === null) !== (row.contact_missing_reason === null));
    if (row.contact_id !== null) proofKind(row.contact_id, ['creator_about', 'submissions']);
    if (row.provenance_id !== null) proofKind(row.provenance_id, ['identity']);
  }
  for (const alias of aliases.values()) {
    const original = required(entities, alias.alias_id);
    const canonical = required(entities, alias.canonical_id);
    need(original.kind === canonical.kind && !aliases.has(alias.canonical_id));
    iso(alias.reviewed_at);
    proofKind(alias.evidence_id, ['identity']);
  }
  const relations = index(env.relations, 'id');
  for (const row of relations.values()) {
    const entity = required(entities, row.entity_id);
    const kind = row.kind;
    appId(row.game_app_id);
    need(kind === 'comp_coverage' ? comparables.has(row.game_app_id) : row.game_app_id === target.app_id);
    iso(row.reviewed_at);
    if (row.fit_note !== null) {
      publicText(row.fit_note);
      need(new TextEncoder().encode(row.fit_note).byteLength <= 200);
    }
    need(row.decision !== 'confirmed' || row.reviewed_at !== null);
    if (kind === 'target_quote') {
      need(entity.kind !== 'community');
      proofKind(row.proof_id, ['steam_quote']);
    } else if (kind === 'community_thread' || kind === 'community_rules') {
      need(entity.kind === 'community');
      proofKind(row.proof_id, [kind]);
    } else {
      need(entity.kind !== 'community');
      proofKind(row.proof_id, entity.kind === 'outlet' ? ['outlet_article'] : [...videos]);
    }
  }
  for (const review of communityReviews.values()) {
    need(required(entities, review.entity_id).kind === 'community');
    iso(review.reviewed_at);
  }
  const usable = selectProofs(env, ctx, proofs, allow, suppressedProofs, approvals.proof);
  const approvedEntities = new Map<string, Row>();
  for (const [id, entity] of entities) {
    const approval = approved(approvals.entity, id, 'entity', entity, env.as_of);
    if (approval && !suppressedEntities.has(id)
      && matchingEvidence(usable, entity.provenance_id, approval.provenance_observation_id)) {
      approvedEntities.set(id, approval);
    }
  }
  const receipts = selectReceipts(env, ctx, allow);
  const verified = target.verification === 'verified' && usable.get(target.proof_id)?.url === steam(target.app_id);
  const comps = new Set<string>();
  for (const comp of comparables.values()) {
    const normalized = {...comp, evidence_ids: sorted([...comp.evidence_ids])};
    const approval = approved(approvals.comparable, comp.app_id, 'comparable', normalized, env.as_of);
    const sources = approval?.evidence.map((ref: Row) => evidence(usable, ref)) ?? [];
    if (verified && comp.review === 'confirmed' && sources.some((e: Row | undefined) => e?.kind === 'steam_app' && e.url === steam(comp.app_id))
      && (comp.kind !== 'demo' || (['active', 'recent'].includes(comp.demo_status)
        && sources.some((e: Row | undefined) => e?.kind === 'igdb_game')))) comps.add(comp.app_id);
  }
  const canonicalIds = new Map<string, string>();
  for (const [id, entityApproval] of approvedEntities) {
    const alias = aliases.get(id);
    const approval = alias && approved(approvals.alias, id, 'alias', alias, env.as_of);
    const targetApproval = alias && approvedEntities.get(alias.canonical_id);
    if (alias && approval && targetApproval && alias.reviewed_at <= env.as_of
      && approval.alias_provenance_observation_id === entityApproval.provenance_observation_id
      && approval.canonical_provenance_observation_id === targetApproval.provenance_observation_id
      && matchingEvidence(usable, alias.evidence_id, alias.evidence_observation_id)) {
      canonicalIds.set(id, alias.canonical_id);
    } else canonicalIds.set(id, id);
  }
  const checks = selectChecks(env, ctx, entities, canonicalIds, policies, allow, usable, approvals.check, approvedEntities);
  const byEntity = new Map<string, Map<string, Row>>();
  for (const row of relations.values()) {
    const entity = canonicalIds.get(row.entity_id);
    const proof = matchingEvidence(usable, row.proof_id, row.observation_id);
    const approval = approved(approvals.relation, row.id, 'relation', row, env.as_of);
    if (!entity || !proof || !approval || approval.entity_provenance_observation_id
      !== approvedEntities.get(row.entity_id)?.provenance_observation_id
      || row.decision !== 'confirmed' || row.reviewed_at > env.as_of) continue;
    if (row.kind === 'target_quote' && proof.url !== steam(target.app_id)) continue;
    if (['target_coverage', 'comp_coverage', 'community_thread'].includes(row.kind) && proof.published.precision === 'unknown') continue;
    if (row.kind === 'comp_coverage' && !comps.has(row.game_app_id)) continue;
    const tag = row.proof_id + '|' + row.game_app_id + '|' + row.kind;
    const mapped = byEntity.get(entity) ?? new Map<string, Row>();
    need(!mapped.has(tag) || mapped.get(tag)!.fit_note === row.fit_note);
    mapped.set(tag, {proof_id: row.proof_id, game_app_id: row.game_app_id, kind: row.kind, fit_note: row.fit_note});
    byEntity.set(entity, mapped);
  }
  const entries: Row[] = [];
  const emitted = new Set<string>();
  if (verified) {
    const blocks = detachedTargetBlocks(env, ctx, policies, approvals,
      approvedEntities, canonicalIds, suppressedProofs);
    emitted.add(target.proof_id);
    for (const id of new Set(canonicalIds.values())) {
      const entity = entities.get(id)!;
      const evidence = [...(byEntity.get(id) ?? new Map()).values()];
      const review = communityReviews.get(id);
      const vetting = review && approved(approvals.community, id, 'review', review, env.as_of);
      const trustedVetting = vetting?.entity_provenance_observation_id === approvedEntities.get(id)?.provenance_observation_id
        ? vetting : undefined;
      const contact = matchingEvidence(usable, entity.contact_id, approvedEntities.get(id)!.contact_observation_id);
      const entry = classify(entity, evidence, checks.get(id), trustedVetting, env.as_of, usable, contact, blocks.has(id));
      entries.push(entry);
      for (const relation of entry.evidence) emitted.add(relation.proof_id);
    }
  }
  const precedence = Object.keys(bucketLabels);
  entries.sort((a, b) => precedence.indexOf(a.bucket) - precedence.indexOf(b.bucket) || compare(a.id, b.id));
  const title = projectTitle(target, ctx.target_title_approval, usable, env.as_of);
  return {schema_version: 1, audience: env.audience, as_of: env.as_of,
    target: {app_id: target.app_id, ...title, verification: verified ? 'verified' : 'unverified', proof_id: verified ? target.proof_id : null},
    status: !verified ? 'unresolved' : comps.size < 3 || entries.some((entry) => entry.bucket === 'unresolved') ? 'incomplete' : 'complete',
    confirmed_comps: sorted([...comps]), entries, proofs: sorted([...emitted]).map((id) => {
      const {kind, url, published, observed_at, verified_at} = usable.get(id)!;
      return {id, kind, url, published, observed_at, verified_at};
    }),
    receipts, spend_status: receipts.some((receipt) => receipt.amount.micros !== null) ? 'recorded' : 'unknown'};
}

function selectReceipts(env: Row, ctx: Row, allow: ReturnType<typeof permissions>): Row[] {
  const rows = index(env.receipts, 'id');
  const projected: Row[] = [];
  for (const id of sorted([...rows.keys()])) {
    const row = rows.get(id)!;
    const amount = row.amount;
    iso(amount.observed_at);
    expire(amount.observed_at, row.expires_at, row.data_class === 'provider');
    need((amount.basis === 'unknown') === (amount.micros === null));
    need(amount.currency === null ? amount.basis === 'unknown' : ctx.currency_codes.includes(amount.currency));
    const policy = allow(row);
    if (!policy || amount.observed_at > env.as_of || (row.expires_at !== null && row.expires_at <= ctx.now)) continue;
    const output: Row = {amount, quota_units: row.quota_units};
    if (ctx.authorized_receipt_ids.includes(id) && policy.receipt_id_audiences.includes(env.audience)) output.id = id;
    projected.push(output);
  }
  return projected;
}

function selectChecks(env: Row, ctx: Row, entities: Map<string, Row>, canonicalIds: Map<string, string>,
  policies: Map<string, Row>, allow: ReturnType<typeof permissions>, usable: Map<string, Row>, approvals: Map<string, Row>,
  approvedEntities: Map<string, Row>): Map<string, Map<string, Row>> {
  const groups = new Map<string, Map<string, Row>>();
  for (const item of index(env.checks, 'id').values()) {
    required(entities, item.entity_id);
    need(item.target_app_id === env.target.app_id);
    iso(item.checked_at);
    const dataClass = sourceClass(item.source, policies.get(item.policy.id)?.data_class ?? 'provider');
    expire(item.checked_at, item.expires_at, dataClass === 'provider');
    const authorized = allow(item) !== undefined;
    const id = canonicalIds.get(item.entity_id);
    if (!id || item.checked_at > env.as_of || item.source_scope !== entities.get(id)!.source_scope) continue;
    const byKind = groups.get(id) ?? new Map<string, Row>();
    const previous = byKind.get(item.kind);
    if (newerCheck(item, previous)) {
      const approval = approved(approvals, item.id, 'check', item, env.as_of);
      const proof = evidence(usable, item.evidence);
      const supportsCheck = item.kind === 'official_quotes'
        ? item.source === 'steam' && proof?.source === 'steam' && proof.kind === 'official_quote_check'
          && proof.url === steam(item.target_app_id)
        : proof?.kind === 'title_check' && proof.source === item.source;
      byKind.set(item.kind, {...item, clear: authorized && item.status === 'complete_clear' && supportsCheck && approval
        && approval.entity_provenance_observation_id === approvedEntities.get(item.entity_id)?.provenance_observation_id
        && (item.expires_at === null || item.expires_at > ctx.now)});
    }
    groups.set(id, byKind);
  }
  // A detached decision omitted from the page can block a stale clearance, but cannot supply one.
  for (const tuple of approvals.values()) {
    const item = tuple.check;
    const canonical = canonicalIds.get(item.entity_id);
    if (!canonical || tuple.approved_at > env.as_of || item.checked_at > env.as_of
      || item.target_app_id !== env.target.app_id || item.source_scope !== entities.get(canonical)!.source_scope) continue;
    const group = groups.get(canonical) ?? new Map<string, Row>();
    if (newerCheck(item, group.get(item.kind))) group.set(item.kind, {...item, clear: false});
    groups.set(canonical, group);
  }
  return groups;
}

function newerCheck(item: Row, current: Row | undefined): boolean {
  return !current || item.checked_at > current.checked_at || (item.checked_at === current.checked_at && item.id < current.id);
}

function classify(entity: Row, evidence: Row[], checks: Map<string, Row> | undefined, review: Row | undefined,
  asOf: string, usable: Map<string, Row>, approvedContact: Row | undefined, hasDetachedCoverage: boolean): Row {
  let bucket = 'unresolved';
  let reason = null;
  let links: Row[] = [];
  const match = (names: string[]) => evidence.filter((row) => names.includes(row.kind));
  if (entity.kind === 'community') {
    const community = (row: Row) => usable.get(row.proof_id)!.url.split('/')[4];
    const threads = match(['community_thread']).filter((row) => row.proof_id === review?.thread.proof_id
      && matchingEvidence(usable, review.thread.proof_id, review.thread.observation_id));
    const rules = match(['community_rules']).filter((row) => row.proof_id === review?.rules.proof_id
      && matchingEvidence(usable, review.rules.proof_id, review.rules.observation_id));
    if (review?.review.decision === 'vetted' && review.review.reviewed_at <= asOf) {
      links = [...threads.filter((t) => rules.some((r) => community(t) === community(r))),
        ...rules.filter((r) => threads.some((t) => community(t) === community(r)))];
    }
    if (links.length) bucket = 'vetted_community';
    else reason = 'community_not_vetted';
  } else {
    links = match(['target_coverage', 'target_quote']);
    const comps = match(['comp_coverage']);
    if (links.length) bucket = 'already_covered';
    else if (!hasDetachedCoverage && comps.length && checks?.get('title_coverage')?.clear && checks?.get('official_quotes')?.clear) {
      bucket = 'net_new';
      links = comps;
    } else reason = comps.length ? 'missing_target_checks' : 'no_comparable_proof';
  }
  links.sort((a, b) => compare(a.proof_id, b.proof_id) || compare(a.game_app_id, b.game_app_id) || compare(a.kind, b.kind));
  const contact = bucket !== 'unresolved' ? approvedContact?.url ?? null : null;
  const missing = contact !== null ? null : bucket === 'unresolved' || entity.contact_id !== null
    ? 'not_permitted' : entity.contact_missing_reason;
  return {id: entity.id, name: entity.name, kind: entity.kind, bucket, reason,
    contact_url: contact, contact_missing_reason: missing, evidence: links};
}

function canonical(value: any): string {
  if (Array.isArray(value)) return '[' + value.map(canonical).join(',') + ']';
  if (!plain(value)) return JSON.stringify(value);
  return '{' + sorted(Object.keys(value)).map((key) => JSON.stringify(key) + ':' + canonical(value[key])).join(',') + '}';
}

function asCsv(output: Row, proofs: Map<string, Row>): string {
  const cell = (input: string | null | undefined) => {
    const text = input ?? '';
    const safe = /^[\p{White_Space}]*[=+\-@]/u.test(text) ? "'" + text : text;
    return '"' + safe.replaceAll('"', '""') + '"';
  };
  const record = (fields: (string | null | undefined)[]) => fields.map(cell).join(',') + '\n';
  let csv = record(['bucket', 'id', 'kind', 'name', 'reason', 'contact_url', 'contact_missing_reason',
    'proof_id', 'game_app_id', 'relation', 'proof_url', 'fit_note']);
  for (const entry of output.entries) {
    const prefix = [entry.bucket, entry.id, entry.kind, entry.name, entry.reason, entry.contact_url, entry.contact_missing_reason];
    const rows = entry.evidence.length ? entry.evidence : [{}];
    for (const row of rows) csv += record([...prefix, row.proof_id, row.game_app_id, row.kind,
      proofs.get(row.proof_id)?.url, row.fit_note]);
  }
  return csv;
}

function asMarkdown(output: Row, proofs: Map<string, Row>): string {
  const encode = (value: string) => value.replace(/[^A-Za-z0-9 \u0080-\u{10ffff}]/gu, (ch) => '&#' + ch.charCodeAt(0) + ';');
  const title = output.target.title === null ? 'Steam AppID ' + output.target.app_id : encode(output.target.title);
  const lines = ['# ' + title, '',
    ['Steam AppID ' + output.target.app_id, output.status, output.as_of].join(' | ')];
  for (const [bucket, label] of Object.entries(bucketLabels)) {
    const entries = output.entries.filter((entry: Row) => entry.bucket === bucket);
    if (!entries.length) continue;
    lines.push('', '## ' + label, '');
    for (const entry of entries) {
      let heading = '- ' + encode(entry.name) + ' (' + entry.id + ')';
      if (entry.reason) heading += ' | ' + entry.reason;
      if (entry.contact_url) heading += ' | Contact <' + entry.contact_url + '>';
      else if (entry.contact_missing_reason) heading += ' | Contact ' + entry.contact_missing_reason;
      lines.push(heading);
      for (const row of entry.evidence) {
        const base = '  - ' + row.kind + ' | ' + row.game_app_id + ' | <' + proofs.get(row.proof_id)!.url + '>';
        lines.push(row.fit_note ? base + ' | ' + encode(row.fit_note) : base);
      }
    }
  }
  return lines.join('\n') + '\n';
}

export function projectDossier(envelope: Uint8Array, context: unknown): Result {
  let policies: Map<string, Row>;
  let approvals: Approvals;
  try {
    need(plain(context) && shape(context, shapes.context));
    iso(context.now);
    appId(context.target_app_id);
    policies = index(context.policies, 'id');
    approvals = trustedApprovals(context);
    for (const policy of policies.values()) {
      need(sourceClass(policy.source, policy.data_class) === policy.data_class);
      need(policy.source !== 'synthetic' || context.usage === 'synthetic');
    }
  } catch (error) {
    if (error instanceof Invalid) return {error: 'invalid_context'};
    throw error;
  }
  try {
    const env = parseEnvelope(envelope);
    need(plain(env) && shape(env, shapes.envelope));
    if (env.target.app_id !== context.target_app_id || env.owner_scope !== context.owner_scope || !context.audiences.includes(env.audience)) {
      appId(env.target.app_id);
      return {error: 'scope_denied'};
    }
    const result = projection(env, context, policies, approvals);
    const proofs = index(result.proofs, 'id');
    return {json: canonical(result) + '\n', csv: env.audience === 'export' ? asCsv(result, proofs) : null,
      markdown: env.audience === 'export' ? asMarkdown(result, proofs) : null};
  } catch (error) {
    if (error instanceof Invalid || error instanceof SyntaxError || error instanceof TypeError && 'code' in error && error.code === 'ERR_ENCODING_INVALID_ENCODED_DATA') {
      return {error: 'invalid_input'};
    }
    throw error;
  }
}

type Approvals = Record<'proof' | 'entity' | 'comparable' | 'relation' | 'alias' | 'community' | 'check', Map<string, Row>>;

function same(first: Row, second: Row | undefined): boolean {
  return second !== undefined && canonical(first) === canonical(second);
}

function validProvenance(provenance: Row): void {
  need((provenance.evidence === null) === (provenance.origin === 'user_supplied'));
}

function trustedDates(record: Row): void {
  for (const [key, value] of Object.entries(record)) {
    if (key.endsWith('_at')) iso(value);
    if (plain(value)) {
      if (key === 'published') iso(value.value);
      else trustedDates(value);
    }
  }
}

function trustedApprovals(ctx: Row): Approvals {
  const groups: [keyof Approvals, string, string][] = [
    ['proof', 'observation', 'id'], ['entity', 'entity', 'id'], ['comparable', 'comparable', 'app_id'],
    ['relation', 'relation', 'id'], ['alias', 'alias', 'alias_id'], ['community', 'review', 'entity_id'], ['check', 'check', 'id'],
  ];
  const result = {} as Approvals;
  for (const [group, field, key] of groups) {
    const indexed = new Map<string, Row>();
    for (const tuple of ctx[group + '_approvals']) {
      const row = tuple[field];
      need(!indexed.has(row[key]));
      trustedDates(tuple);
      indexed.set(row[key], tuple);
    }
    result[group] = indexed;
  }
  for (const tuple of result.proof.values()) {
    need(tuple.capture.proof_id === tuple.proof.id && tuple.observation.capture_id === tuple.capture.id);
  }
  for (const tuple of result.entity.values()) {
    need(tuple.entity.provenance_id !== null && (tuple.entity.contact_id !== null || tuple.contact_observation_id === null));
  }
  for (const tuple of result.comparable.values()) {
    const ids = tuple.evidence.map((ref: Row) => ref.proof_id);
    need(new Set(ids).size === ids.length && ids.every((id: string) => tuple.comparable.evidence_ids.includes(id)));
    result.comparable.set(tuple.comparable.app_id, {...tuple,
      comparable: {...tuple.comparable, evidence_ids: sorted([...tuple.comparable.evidence_ids])}});
  }
  for (const tuple of result.alias.values()) need(tuple.alias.alias_id !== tuple.alias.canonical_id);
  for (const tuple of result.community.values()) {
    need(tuple.thread.proof_id !== tuple.rules.proof_id && tuple.thread.observation_id !== tuple.rules.observation_id);
  }
  const title = ctx.target_title_approval;
  if (title !== null) {
    trustedDates(title);
    appId(title.app_id);
    publicText(title.title);
    validProvenance(title.provenance);
  }
  return result;
}

function approved(table: Map<string, Row>, id: string, field: string, row: Row, asOf: string): Row | undefined {
  const tuple = table.get(id);
  return tuple && tuple.approved_at <= asOf && same(tuple[field], row) ? tuple : undefined;
}

function matchingEvidence(usable: Map<string, Row>, proofId: string | null, revision: string | null): Row | undefined {
  if (proofId === null || revision === null) return undefined;
  const proof = usable.get(proofId);
  return proof?.observation_id === revision ? proof : undefined;
}

function evidence(usable: Map<string, Row>, reference: Row | null): Row | undefined {
  return reference ? matchingEvidence(usable, reference.proof_id, reference.observation_id) : undefined;
}

function suppression(ctx: Row, approvals: Approvals): [Set<string>, Set<string>] {
  const entities = new Set<string>(ctx.suppressed_entities);
  const proofs = new Set<string>(ctx.suppressed_proofs);
  const aliases = [...approvals.alias.values()].filter((tuple) => tuple.approved_at <= ctx.now).map((tuple) => tuple.alias);
  // A retained pair continues to protect both sides when evidence is expired or outside the requested as-of.
  const groups = new Map<string, Set<string>>();
  for (const alias of aliases) {
    for (const [from, to] of [[alias.alias_id, alias.canonical_id], [alias.canonical_id, alias.alias_id]]) {
      const group = groups.get(from) ?? new Set<string>();
      group.add(to);
      groups.set(from, group);
    }
  }
  const queue = [...entities];
  for (let cursor = 0; cursor < queue.length; cursor++) {
    for (const id of groups.get(queue[cursor]) ?? []) {
      if (entities.has(id)) continue;
      entities.add(id);
      queue.push(id);
    }
  }
  for (const alias of aliases) if (entities.has(alias.alias_id)) proofs.add(alias.evidence_id);
  for (const id of entities) {
    const tuple = approvals.entity.get(id);
    if (tuple && tuple.approved_at <= ctx.now) {
      proofs.add(tuple.entity.provenance_id);
      if (tuple.entity.contact_id) proofs.add(tuple.entity.contact_id);
    }
  }
  for (const tuple of approvals.relation.values()) {
    if (tuple.approved_at <= ctx.now && entities.has(tuple.relation.entity_id)) proofs.add(tuple.relation.proof_id);
  }
  return [entities, proofs];
}

function projectTitle(target: Row, approval: Row | null, usable: Map<string, Row>, asOf: string): Row {
  const provenance = target.title_provenance;
  if (approval && provenance && approval.approved_at <= asOf && approval.app_id === target.app_id
    && approval.title === target.title && same(approval.provenance, provenance)) {
    if (provenance.origin === 'user_supplied') return {title: target.title, title_status: 'unverified'};
    const source = evidence(usable, provenance.evidence);
    if (source?.kind === 'steam_app' && source.source === 'steam' && source.url === steam(target.app_id)) {
      return {title: target.title, title_status: 'verified'};
    }
  }
  return {title: null, title_status: 'withheld'};
}
