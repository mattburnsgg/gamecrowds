"""Project a permissioned v1 dossier from submitted bytes and detached controls."""

from datetime import date, datetime
import json
import re


# Input shape guards compiled from schema.json. The parity test checks the source table.
_SHAPES = json.loads(r'''
{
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
}
''')

_MAX_PAGE = 262_144
_VIDEOS = {"youtube_video", "twitch_video", "twitch_clip"}
_BUCKETS = {
    "already_covered": "Already Covered (Re-engage at Launch)",
    "net_new": "New creators to pitch",
    "vetted_community": "Vetted Public Communities",
    "unresolved": "Unresolved",
}
_JSON_TOKENS = re.compile(r'"(?:[^"\\]|\\[\s\S])*"|[{}\[\]]|-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?')
_BAD_TEXT = re.compile(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]")
_URL = re.compile(r"https://([a-z0-9.-]+)(/[^#%\\]*)")
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_LINKS = {
    "youtube_video": ("www.youtube.com", r"/watch\?v=[A-Za-z0-9_-]{11}"),
    "twitch_video": ("www.twitch.tv", r"/videos/[1-9][0-9]*"),
    "twitch_clip": ("clips.twitch.tv", r"/[A-Za-z0-9_-]+"),
    "steam_app": ("store.steampowered.com", r"/app/[1-9][0-9]{0,9}/"),
    "steam_quote": ("store.steampowered.com", r"/app/[1-9][0-9]{0,9}/"),
    "official_quote_check": ("store.steampowered.com", r"/app/[1-9][0-9]{0,9}/"),
    "igdb_game": ("www.igdb.com", r"/games/[A-Za-z0-9_-]+"),
    "creator_about": ("www.youtube.com", r"/(?:@[A-Za-z0-9_-]+|channel/[A-Za-z0-9_-]+)/about"),
    "community_thread": ("www.reddit.com", r"/r/[A-Za-z0-9_-]+/comments/[A-Za-z0-9_-]+/[A-Za-z0-9_-]+/"),
    "community_rules": ("www.reddit.com", r"/r/[A-Za-z0-9_-]+/about/rules/"),
}
_SOURCE_KINDS = {
    "youtube_video": {"youtube", "youtube_serp"},
    "twitch_video": {"twitch"}, "twitch_clip": {"twitch"},
    "steam_app": {"steam"}, "steam_quote": {"steam"},
    "igdb_game": {"igdb"}, "community_thread": {"google_serp"},
    "community_rules": {"google_serp"}, "outlet_article": {"google_serp"},
    "creator_about": {"google_serp"}, "submissions": {"google_serp"}, "identity": {"google_serp"},
}


class _Invalid(ValueError):
    pass


def _need(condition):
    if not condition:
        raise _Invalid()


def _public_text(value):
    _need(re.search(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}", value) is None)


def _shape(value, rule):
    kind, *args = rule
    if kind == "ref":
        return _shape(value, _SHAPES[args[0]])
    if kind == "one":
        return any(_shape(value, candidate) for candidate in args[0])
    if kind == "enum":
        return any(type(value) is type(choice) and value == choice for choice in args[0])
    if kind == "null":
        return value is None
    if kind == "bool":
        return type(value) is bool
    if kind == "int":
        return type(value) is int and args[0] <= value <= args[1]
    if kind == "str":
        lower, upper, pattern = args
        return (type(value) is str and lower <= len(value) <= upper and not _BAD_TEXT.search(value)
                and (pattern is None or re.fullmatch(pattern, value) is not None))
    if kind == "array":
        upper, distinct, child = args
        return (type(value) is list and len(value) <= upper and all(_shape(item, child) for item in value)
                and (not distinct or len(set(value)) == len(value)))
    if kind == "obj":
        fields = args[0]
        return type(value) is dict and value.keys() == fields.keys() and all(
            _shape(value[key], child) for key, child in fields.items())
    raise RuntimeError("Unknown compiled shape")


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        _need(key not in result)
        result[key] = value
    return result


def _exact_integer(token):
    coefficient, _, exponent = token.lower().partition("e")
    whole, _, fraction = coefficient.lstrip("-").partition(".")
    digits = (whole + fraction).lstrip("0")
    if not digits:
        return 0
    magnitude = exponent.lstrip('+-').lstrip('0')
    _need(len(magnitude) <= 6)
    shifts = (int(magnitude or '0') * (-1 if exponent.startswith('-') else 1)) - len(fraction)
    trailing = len(digits) - len(digits.rstrip("0"))
    _need(shifts >= -trailing and len(digits) + shifts <= 16)
    if shifts < 0:
        digits = digits[:shifts]
    else:
        digits += "0" * shifts
    return int(digits) * (-1 if token.startswith("-") else 1)


def _bad_constant(_token):
    raise _Invalid()


def _parse(envelope):
    _need(type(envelope) is bytes and len(envelope) <= _MAX_PAGE)
    text = envelope.decode("utf-8")
    depth = 0
    for match in _JSON_TOKENS.finditer(text):
        if match[0] in ("{", "["):
            depth += 1
            _need(depth <= 16)
        elif match[0] in ("}", "]"):
            depth -= 1
    return json.loads(text, object_pairs_hook=_unique_object, parse_float=_exact_integer,
                      parse_constant=_bad_constant)


def _iso(value):
    if value is None:
        return
    date.fromisoformat(value[:10])
    if len(value) > 10:
        datetime.fromisoformat(value[:-1] + "+00:00")


def _available(published, as_of):
    if published["precision"] == "unknown":
        return True
    if published["precision"] == "day":
        return published["value"] < as_of[:10]
    return published["value"] <= as_of


def _appid(value):
    _need(int(value) <= 4_294_967_295)


def _index(rows, key):
    result = {}
    for row in rows:
        identity = row[key]
        _need(identity not in result)
        result[identity] = row
    return result


def _required(rows, identity):
    _need(identity in rows)
    return rows[identity]


def _expiry(start, expires, required):
    _iso(expires)
    _need(not required if expires is None else expires > start)


def _steam(app):
    return "https://store.steampowered.com/app/" + app + "/"


def _url_host(url, kind):
    match = _URL.fullmatch(url)
    _need(match)
    host, path = match.groups()
    labels = host.split(".")
    _need(len(labels) >= 2 and re.fullmatch(r"[a-z][a-z0-9-]*", labels[-1])
          and all(_LABEL.fullmatch(part) and not part.startswith("xn--") for part in labels)
          and labels[-1] not in {"localhost", "local", "internal", "lan", "onion"}
          and "//" not in path and not {".", ".."}.intersection(path.split("/")))
    if kind in _LINKS:
        expected_host, pattern = _LINKS[kind]
        _need(host == expected_host and re.fullmatch(pattern, path))
    else:
        _need(re.fullmatch(r"(?:/[A-Za-z0-9._-]+)+/?", path))
    if kind in {"steam_app", "steam_quote", "official_quote_check"}:
        _appid(path.split("/")[2])
    return host


def _source_class(source, asserted):
    if source == "synthetic":
        return asserted
    return "first_party" if source == "owner" else "provider"


def _permissions(env, ctx, policies):
    revisions = {}
    operations = ["capture", "retain", "display"]
    if env["audience"] != "private":
        operations.append("export")

    def allow(row):
        reference = row["policy"]
        policy = policies.get(reference["id"])
        source = row["source"]
        data_class = row.get("data_class",
                             _source_class(source, policy["data_class"] if policy else "provider"))
        _need(data_class == _source_class(source, data_class)
              and (source != "synthetic" or ctx["usage"] == "synthetic"))
        revision = (reference["id"], reference["version"])
        profile = (source, row["rights_basis"], data_class)
        _need(revisions.setdefault(revision, profile) == profile)
        if policy is None or policy["version"] != reference["version"]:
            return None
        _need(profile == (policy["source"], policy["rights_basis"], policy["data_class"]))
        if policy["active"] and env["audience"] in policy["audiences"] and all(
            row["allowed"][operation] and policy["allowed"][operation] for operation in operations
        ):
            return policy
        return None
    return allow


def _select_proofs(env, ctx, proofs, allow, suppressed, approvals):
    captures = _index(env["captures"], "id")
    capture_policies = {}
    history = {}
    immutable = {}
    for identity, capture in captures.items():
        proof = _required(proofs, capture["proof_id"])
        _iso(capture["captured_at"])
        if proof["kind"] == "official_quote_check":
            _need(capture["source"] == "steam")
        elif proof["kind"] != "title_check":
            _need(capture["source"] in {"owner", "synthetic"} | _SOURCE_KINDS[proof["kind"]])
        capture_policies[identity] = allow(capture)
    for row in _index(env["observations"], "id").values():
        capture = _required(captures, row["capture_id"])
        proof = _required(proofs, capture["proof_id"])
        seen, verified, url = row["observed_at"], row["verified_at"], row["url"]
        _iso(seen)
        _iso(verified)
        _iso(row["published"]["value"])
        _need(capture["captured_at"] <= seen)
        _need(row["status"] != "verified" or (url is not None and verified is not None and capture["outcome"] == "complete"))
        _need(verified is None or (row["status"] == "verified" and seen <= verified))
        _expiry(verified or seen, row["expires_at"], capture["data_class"] == "provider")
        if url is not None:
            _url_host(url, proof["kind"])
            if proof["kind"] in _VIDEOS:
                _need(immutable.setdefault(url, proof["id"]) == proof["id"])
        history.setdefault(proof["id"], []).append(row)
    latest_trusted_version = {}
    for item in approvals.values():
        proof, capture, observation = (item[key] for key in ("proof", "capture", "observation"))
        if (item["approved_at"] <= env["as_of"] and capture["outcome"] == "complete"
                and observation["observed_at"] <= env["as_of"]):
            identity = proof["id"]
            latest_trusted_version[identity] = max(latest_trusted_version.get(identity, 0),
                                                   observation["payload_version"])
    selected = {}
    for identity, revisions in history.items():
        kind = proofs[identity]["kind"]
        latest, previous, fixed_media = None, None, None
        for row in sorted(revisions, key=lambda item: item["payload_version"]):
            _need(previous is None or (row["payload_version"] > previous["payload_version"]
                                       and row["observed_at"] >= previous["observed_at"]))
            previous = row
            if kind in _VIDEOS and row["url"] is not None:
                _need(fixed_media is None or fixed_media == row["url"])
                fixed_media = row["url"]
            if captures[row["capture_id"]]["outcome"] == "complete" and row["observed_at"] <= env["as_of"]:
                latest = row
        if (latest is None or latest["payload_version"] < latest_trusted_version.get(identity, 0)
                or identity in suppressed or latest["status"] != "verified"
                or latest["verified_at"] > env["as_of"]
                or (latest["expires_at"] is not None and latest["expires_at"] <= ctx["now"])
                or not _available(latest["published"], env["as_of"])):
            continue
        capture = captures[latest["capture_id"]]
        approval = approvals.get(latest["id"])
        if (approval is None or approval["approved_at"] > env["as_of"] or approval["proof"] != proofs[identity]
                or approval["capture"] != capture or approval["observation"] != latest):
            continue
        policy = capture_policies[latest["capture_id"]]
        if policy is not None and _url_host(latest["url"], kind) in policy["hosts"]:
            selected[identity] = {key: latest[key] for key in ("url", "published", "observed_at", "verified_at")}
            selected[identity].update(id=identity, kind=kind, observation_id=latest["id"], source=capture["source"])
    return selected


def _select_receipts(env, ctx, allow):
    receipts = []
    for identity, row in sorted(_index(env["receipts"], "id").items()):
        amount = row["amount"]
        _iso(amount["observed_at"])
        _expiry(amount["observed_at"], row["expires_at"], row["data_class"] == "provider")
        _need((amount["basis"] == "unknown") == (amount["micros"] is None))
        _need(amount["basis"] == "unknown" if amount["currency"] is None
              else amount["currency"] in ctx["currency_codes"])
        policy = allow(row)
        if (policy is None or amount["observed_at"] > env["as_of"]
                or (row["expires_at"] is not None and row["expires_at"] <= ctx["now"])):
            continue
        projected = {"amount": amount, "quota_units": row["quota_units"]}
        if identity in ctx["authorized_receipt_ids"] and env["audience"] in policy["receipt_id_audiences"]:
            projected["id"] = identity
        receipts.append(projected)
    return receipts


def _select_checks(env, ctx, entities, canonical_ids, policies, allow, usable, approvals, approved_entities):
    grouped = {}
    for row in _index(env["checks"], "id").values():
        _required(entities, row["entity_id"])
        _need(row["target_app_id"] == env["target"]["app_id"])
        _iso(row["checked_at"])
        policy = policies.get(row["policy"]["id"])
        data_class = _source_class(row["source"], policy["data_class"] if policy else "provider")
        _expiry(row["checked_at"], row["expires_at"], data_class == "provider")
        allowed = allow(row) is not None
        identity = canonical_ids.get(row["entity_id"])
        if (identity is None or row["checked_at"] > env["as_of"]
                or row["source_scope"] != entities[identity]["source_scope"]):
            continue
        by_kind = grouped.setdefault(identity, {})
        previous = by_kind.get(row["kind"])
        if _newer_check(row, previous):
            approval = _approved(approvals, row["id"], "check", row, env["as_of"])
            proof = _evidence(usable, row["evidence"]) or {}
            if row["kind"] == "official_quotes":
                supports = (row["source"] == proof.get("source") == "steam"
                            and proof.get("kind") == "official_quote_check"
                            and proof["url"] == _steam(row["target_app_id"]))
            else:
                supports = proof.get("kind") == "title_check" and proof["source"] == row["source"]
            by_kind[row["kind"]] = {
                **row, "clear": (allowed and row["status"] == "complete_clear" and supports and approval
                                 and approval["entity_provenance_observation_id"]
                                 == approved_entities[row["entity_id"]]["provenance_observation_id"]
                                 and (row["expires_at"] is None or row["expires_at"] > ctx["now"])),
            }
    # An omitted detached decision can block stale clearance, but can never supply clearance.
    for item in approvals.values():
        row = item["check"]
        canonical = canonical_ids.get(row["entity_id"])
        if (canonical is None or item["approved_at"] > env["as_of"] or row["checked_at"] > env["as_of"]
                or row["target_app_id"] != env["target"]["app_id"]
                or row["source_scope"] != entities[canonical]["source_scope"]):
            continue
        group = grouped.setdefault(canonical, {})
        if _newer_check(row, group.get(row["kind"])):
            group[row["kind"]] = {**row, "clear": False}
    return grouped


def _newer_check(row, current):
    return (current is None or row["checked_at"] > current["checked_at"]
            or (row["checked_at"] == current["checked_at"] and row["id"] < current["id"]))


def _classify(entity, evidence, checks, review, as_of, usable, approved_contact, has_detached_coverage):
    bucket, reason, links = "unresolved", None, []
    if entity["kind"] == "community":
        def community(row):
            return usable[row["proof_id"]]["url"].split("/")[4]

        if review and review["review"]["decision"] == "vetted" and review["review"]["reviewed_at"] <= as_of:
            threads = [row for row in evidence if row["kind"] == "community_thread"
                       and row["proof_id"] == review["thread"]["proof_id"] and _evidence(usable, review["thread"])]
            rules = [row for row in evidence if row["kind"] == "community_rules"
                     and row["proof_id"] == review["rules"]["proof_id"] and _evidence(usable, review["rules"])]
            thread_names = {community(row) for row in threads}
            rule_names = {community(row) for row in rules}
            links = ([row for row in threads if community(row) in rule_names]
                     + [row for row in rules if community(row) in thread_names])
        if links:
            bucket = "vetted_community"
        else:
            reason = "community_not_vetted"
    else:
        links = [row for row in evidence if row["kind"] in {"target_coverage", "target_quote"}]
        comps = [row for row in evidence if row["kind"] == "comp_coverage"]
        if links:
            bucket = "already_covered"
        elif not has_detached_coverage and comps and all(checks.get(kind, {}).get("clear") for kind in ("title_coverage", "official_quotes")):
            bucket, links = "net_new", comps
        else:
            reason = "missing_target_checks" if comps else "no_comparable_proof"
    links.sort(key=lambda row: (row["proof_id"], row["game_app_id"], row["kind"]))
    contact = approved_contact["url"] if bucket != "unresolved" and approved_contact else None
    missing = None
    if contact is None:
        missing = ("not_permitted" if bucket == "unresolved" or entity["contact_id"] is not None
                   else entity["contact_missing_reason"])
    return {"id": entity["id"], "name": entity["name"], "kind": entity["kind"], "bucket": bucket,
            "reason": reason, "contact_url": contact, "contact_missing_reason": missing, "evidence": links}


def _validate_comps(env, comparables, proof_kind):
    _need(env["request_kind"] != "manual_comps" or len(comparables) >= 3)
    for row in comparables.values():
        _public_text(row['title'])
        app, base = row["app_id"], row["base_app_id"]
        _appid(app)
        _need(app != env["target"]["app_id"])
        if row["kind"] == "base":
            _need(base is None and row["demo_status"] == "not_applicable")
        else:
            _need(base is not None and base != app and row["demo_status"] != "not_applicable")
            _appid(base)
            _need(base not in comparables or comparables[base]["kind"] == "base")
        for evidence in row["evidence_ids"]:
            proof_kind(evidence, {"steam_app", "igdb_game"})


def _validate_identities(entities, aliases, proof_kind):
    for row in entities.values():
        _public_text(row['name'])
        _need((row["contact_id"] is None) != (row["contact_missing_reason"] is None))
        if row["contact_id"] is not None:
            proof_kind(row["contact_id"], {"creator_about", "submissions"})
        if row["provenance_id"] is not None:
            proof_kind(row["provenance_id"], {"identity"})
    for alias in aliases.values():
        original = _required(entities, alias["alias_id"])
        canonical = _required(entities, alias["canonical_id"])
        _need(original["kind"] == canonical["kind"] and alias["canonical_id"] not in aliases)
        _iso(alias["reviewed_at"])
        proof_kind(alias["evidence_id"], {"identity"})


def _validate_relations(relations, entities, comparables, app, proof_kind):
    for row in relations.values():
        entity = _required(entities, row["entity_id"])
        kind = row["kind"]
        _appid(row["game_app_id"])
        _need(row["game_app_id"] in comparables if kind == "comp_coverage" else row["game_app_id"] == app)
        _iso(row["reviewed_at"])
        if row["fit_note"] is not None:
            _public_text(row["fit_note"])
            _need(len(row["fit_note"].encode("utf-8")) <= 200)
        _need(row["decision"] != "confirmed" or row["reviewed_at"] is not None)
        if kind == "target_quote":
            _need(entity["kind"] != "community")
            proof_kind(row["proof_id"], {"steam_quote"})
        elif kind in {"community_thread", "community_rules"}:
            _need(entity["kind"] == "community")
            proof_kind(row["proof_id"], {kind})
        else:
            _need(entity["kind"] != "community")
            proof_kind(row["proof_id"], {"outlet_article"} if entity["kind"] == "outlet" else _VIDEOS)


def _canonical_entities(available, aliases, usable, approvals, as_of):
    result = {}
    for identity, entity in available.items():
        alias = aliases.get(identity)
        admission = alias and _approved(approvals, identity, "alias", alias, as_of)
        canonical = alias and available.get(alias["canonical_id"])
        if (admission and canonical and alias["reviewed_at"] <= as_of
                and admission["alias_provenance_observation_id"] == entity["provenance_observation_id"]
                and admission["canonical_provenance_observation_id"] == canonical["provenance_observation_id"]
                and _matching_evidence(usable, alias["evidence_id"], alias["evidence_observation_id"])):
            result[identity] = alias["canonical_id"]
        else:
            result[identity] = identity
    return result


def _map_evidence(relations, canonical, usable, comps, target_app, as_of, approvals, approved_entities):
    result = {}
    for row in relations.values():
        entity = canonical.get(row["entity_id"])
        proof = _matching_evidence(usable, row["proof_id"], row["observation_id"])
        kind = row["kind"]
        approval = _approved(approvals, row["id"], "relation", row, as_of)
        if (not entity or not proof or not approval or approval["entity_provenance_observation_id"]
                != approved_entities[row["entity_id"]]["provenance_observation_id"]
                or row["decision"] != "confirmed" or row["reviewed_at"] > as_of):
            continue
        if kind == "target_quote" and proof["url"] != _steam(target_app):
            continue
        if kind in {"target_coverage", "comp_coverage", "community_thread"} and proof["published"]["precision"] == "unknown":
            continue
        if kind == "comp_coverage" and row["game_app_id"] not in comps:
            continue
        tag = (row["proof_id"], row["game_app_id"], kind)
        group = result.setdefault(entity, {})
        _need(tag not in group or group[tag]["fit_note"] == row["fit_note"])
        group[tag] = {key: row[key] for key in ("proof_id", "game_app_id", "kind", "fit_note")}
    return result


def _detached_target_blocks(env, ctx, policies, approvals, approved_entities, canonical_ids, suppressed):
    # Trusted coverage can only remove net-new eligibility. It never enters the submitted-only proof map.
    as_of = env["as_of"]
    newest = {}
    for item in approvals["proof"].values():
        proof, capture, observation = (item[key] for key in ("proof", "capture", "observation"))
        if item["approved_at"] <= as_of and capture["outcome"] == "complete" and observation["observed_at"] <= as_of:
            identity = proof["id"]
            newest[identity] = max(newest.get(identity, 0), observation["payload_version"])
    blocks = set()
    for item in approvals["relation"].values():
        row = item["relation"]
        identity = canonical_ids.get(row["entity_id"])
        entity = approved_entities.get(row["entity_id"])
        if (identity is None or entity is None or entity["entity"]["kind"] == "community"
                or item["approved_at"] > as_of or row["decision"] != "confirmed"
                or row["reviewed_at"] is None or row["reviewed_at"] > as_of or row["game_app_id"] != env["target"]["app_id"]
                or item["entity_provenance_observation_id"] != entity["provenance_observation_id"]
                or row["kind"] not in {"target_coverage", "target_quote"} or row["proof_id"] in suppressed):
            continue
        media = approvals["proof"].get(row["observation_id"])
        if (media is None or media["proof"]["id"] != row["proof_id"] or media["approved_at"] > as_of
                or media["observation"]["payload_version"] != newest.get(row["proof_id"])):
            continue
        if _eligible_detached_coverage(row, media, entity["entity"]["kind"], as_of, ctx["now"],
                                       lambda capture: _permissions(env, ctx, policies)(capture)):
            blocks.add(identity)
    return blocks


def _eligible_detached_coverage(relation, item, entity_kind, as_of, now, allow):
    proof, capture, observation = (item[key] for key in ("proof", "capture", "observation"))
    observed, verified, expires = (observation[key] for key in ("observed_at", "verified_at", "expires_at"))
    if (capture["outcome"] != "complete" or observation["status"] != "verified" or verified is None
            or observation["url"] is None or not capture["captured_at"] <= observed <= verified <= as_of
            or (expires is not None and expires <= now) or not _available(observation["published"], as_of)):
        return False
    if relation["kind"] == "target_quote":
        if proof["kind"] != "steam_quote" or observation["url"] != _steam(relation["game_app_id"]):
            return False
    else:
        media_kinds = {"outlet_article"} if entity_kind == "outlet" else _VIDEOS
        if observation["published"]["precision"] == "unknown" or proof["kind"] not in media_kinds:
            return False
    try:
        if capture["source"] not in {"owner", "synthetic"} | _SOURCE_KINDS[proof["kind"]]:
            return False
        _expiry(verified, expires, capture["data_class"] == "provider")
        policy = allow(capture)
        return policy is not None and _url_host(observation["url"], proof["kind"]) in policy["hosts"]
    except _Invalid:
        return False


def _projection(env, ctx, policies, approvals):
    as_of, target = env["as_of"], env["target"]
    app = target["app_id"]
    _need((target["title"] is None) == (target["title_provenance"] is None))
    if target["title"] is not None:
        _public_text(target["title"])
        _valid_provenance(target["title_provenance"])
    _appid(app)
    _iso(as_of)
    _need(as_of <= ctx["now"])
    _need(env["input_url"] == _steam(app) if env["request_kind"] == "steam_url" else env["input_url"] is None)
    _need((target["verification"] == "verified") == (target["proof_id"] is not None))
    allow = _permissions(env, ctx, policies)
    proofs = _index(env["proofs"], "id")

    def proof_kind(identity, kinds):
        _need(_required(proofs, identity)["kind"] in kinds)

    if target["proof_id"] is not None:
        proof_kind(target["proof_id"], {"steam_app"})
    comparables = _index(env["comparables"], "app_id")
    entities = _index(env["entities"], "id")
    aliases = _index(env["aliases"], "alias_id")
    reviews = _index(env["community_reviews"], "entity_id")
    _validate_comps(env, comparables, proof_kind)
    _validate_identities(entities, aliases, proof_kind)
    excluded_entities, excluded_proofs = _suppression(ctx, approvals)
    relations = _index(env["relations"], "id")
    _validate_relations(relations, entities, comparables, app, proof_kind)
    for review in reviews.values():
        _need(_required(entities, review["entity_id"])["kind"] == "community")
        _iso(review["reviewed_at"])
    usable = _select_proofs(env, ctx, proofs, allow, excluded_proofs, approvals["proof"])
    approved_entities = {}
    for identity, row in entities.items():
        approved = _approved(approvals["entity"], identity, "entity", row, as_of)
        if (approved and identity not in excluded_entities
                and _matching_evidence(usable, row["provenance_id"], approved["provenance_observation_id"])):
            approved_entities[identity] = approved
    receipts = _select_receipts(env, ctx, allow)
    verified = target["verification"] == "verified" and usable.get(target["proof_id"], {}).get("url") == _steam(app)
    comps = set()
    if verified:
        for row in comparables.values():
            normalized = {**row, "evidence_ids": sorted(row["evidence_ids"])}
            approval = _approved(approvals["comparable"], row["app_id"], "comparable", normalized, as_of)
            links = [(_evidence(usable, ref) or {}) for ref in approval["evidence"]] if approval else []
            if (row["review"] == "confirmed" and any(link.get("kind") == "steam_app"
                   and link["url"] == _steam(row["app_id"]) for link in links)
                    and (row["kind"] != "demo" or (row["demo_status"] in {"active", "recent"}
                         and any(link.get("kind") == "igdb_game" for link in links)))):
                comps.add(row["app_id"])
    canonical = _canonical_entities(approved_entities, aliases, usable, approvals["alias"], as_of)
    checks = _select_checks(env, ctx, entities, canonical, policies, allow, usable, approvals["check"], approved_entities)
    evidence = _map_evidence(relations, canonical, usable, comps, app, as_of, approvals["relation"], approved_entities)
    entries, emitted = [], set()
    if verified:
        blocks = _detached_target_blocks(env, ctx, policies, approvals,
                                         approved_entities, canonical, excluded_proofs)
        emitted.add(target["proof_id"])
        for identity in set(canonical.values()):
            entity = entities[identity]
            entity_approval = approved_entities[identity]
            review = reviews.get(identity)
            vetting = review and _approved(approvals["community"], identity, "review", review, as_of)
            if vetting and vetting["entity_provenance_observation_id"] != entity_approval["provenance_observation_id"]:
                vetting = None
            contact = _matching_evidence(usable, entity["contact_id"], entity_approval["contact_observation_id"])
            entry = _classify(entity, list(evidence.get(identity, {}).values()),
                              checks.get(identity, {}), vetting, as_of, usable, contact, identity in blocks)
            entries.append(entry)
            emitted.update(row["proof_id"] for row in entry["evidence"])
    precedence = list(_BUCKETS)
    entries.sort(key=lambda row: (precedence.index(row["bucket"]), row["id"]))
    status = "unresolved"
    if verified:
        status = ("incomplete" if len(comps) < 3 or any(row["bucket"] == "unresolved" for row in entries)
                  else "complete")
    return {"schema_version": 1, "audience": env["audience"], "as_of": as_of,
            "target": {"app_id": app, **_project_title(target, ctx["target_title_approval"], usable, as_of),
                       "verification": "verified" if verified else "unverified",
                       "proof_id": target["proof_id"] if verified else None}, "status": status,
            "confirmed_comps": sorted(comps), "entries": entries,
            "proofs": [{key: usable[identity][key]
                        for key in ("id", "kind", "url", "published", "observed_at", "verified_at")}
                       for identity in sorted(emitted)], "receipts": receipts,
            "spend_status": "recorded" if any(row["amount"]["micros"] is not None for row in receipts) else "unknown"}


def _csv(output, proofs):
    def record(values):
        cells = []
        for value in values:
            text = value or ""
            if text.lstrip().startswith(("=", "+", "-", "@")):
                text = "'" + text
            cells.append('"' + text.replace('"', '""') + '"')
        return ",".join(cells)

    lines = [record(("bucket", "id", "kind", "name", "reason", "contact_url", "contact_missing_reason",
                     "proof_id", "game_app_id", "relation", "proof_url", "fit_note"))]
    for entry in output["entries"]:
        prefix = [entry[field] for field in
                  ("bucket", "id", "kind", "name", "reason", "contact_url", "contact_missing_reason")]
        for row in entry["evidence"] or [{}]:
            lines.append(record([*prefix, row.get("proof_id"), row.get("game_app_id"), row.get("kind"),
                                 proofs.get(row.get("proof_id"), {}).get("url"), row.get("fit_note")]))
    return "\n".join(lines) + "\n"


def _markdown(output, proofs):
    def encode(text):
        return re.sub(r"[^A-Za-z0-9 \u0080-\U0010ffff]", lambda match: f"&#{ord(match[0])};", text)

    title = output["target"]["title"]
    heading = "Steam AppID " + output["target"]["app_id"] if title is None else encode(title)
    lines = ["# " + heading, "",
             " | ".join(("Steam AppID " + output["target"]["app_id"], output["status"], output["as_of"]))]
    for bucket, label in _BUCKETS.items():
        entries = [row for row in output["entries"] if row["bucket"] == bucket]
        if not entries:
            continue
        lines.extend(("", "## " + label, ""))
        for entry in entries:
            heading = "- " + encode(entry["name"]) + " (" + entry["id"] + ")"
            if entry["reason"]:
                heading += " | " + entry["reason"]
            if entry["contact_url"]:
                heading += " | Contact <" + entry["contact_url"] + ">"
            elif entry["contact_missing_reason"]:
                heading += " | Contact " + entry["contact_missing_reason"]
            lines.append(heading)
            for row in entry["evidence"]:
                base = "  - " + " | ".join((row["kind"], row["game_app_id"], "<" + proofs[row["proof_id"]]["url"] + ">"))
                lines.append(base + " | " + encode(row["fit_note"]) if row["fit_note"] else base)
    return "\n".join(lines) + "\n"


def project_dossier(envelope: bytes, context: object) -> dict:
    """Return canonical exports or a fixed error code without including input data."""
    try:
        _need(_shape(context, _SHAPES["context"]))
        _iso(context["now"])
        _appid(context["target_app_id"])
        policies = _index(context["policies"], "id")
        approvals = _trusted_approvals(context)
        for policy in policies.values():
            _need(_source_class(policy["source"], policy["data_class"]) == policy["data_class"]
                  and (policy["source"] != "synthetic" or context["usage"] == "synthetic"))
    except ValueError:
        return {"error": "invalid_context"}

    try:
        env = _parse(envelope)
        _need(_shape(env, _SHAPES["envelope"]))
        _appid(env["target"]["app_id"])
        if (env["target"]["app_id"] != context["target_app_id"] or env["owner_scope"] != context["owner_scope"]
                or env["audience"] not in context["audiences"]):
            return {"error": "scope_denied"}
        result = _projection(env, context, policies, approvals)
        proofs = _index(result["proofs"], "id")
        return {"json": json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n",
                "csv": _csv(result, proofs) if env["audience"] == "export" else None,
                "markdown": _markdown(result, proofs) if env["audience"] == "export" else None}
    except ValueError:
        return {"error": "invalid_input"}


def _valid_provenance(provenance):
    _need((provenance["evidence"] is None) == (provenance["origin"] == "user_supplied"))


def _trusted_dates(record):
    for key, value in record.items():
        if key.endswith("_at"):
            _iso(value)
        if isinstance(value, dict):
            if key == "published":
                _iso(value["value"])
            else:
                _trusted_dates(value)


def _trusted_approvals(ctx):
    groups = (("proof", "observation", "id"), ("entity", "entity", "id"),
              ("comparable", "comparable", "app_id"), ("relation", "relation", "id"),
              ("alias", "alias", "alias_id"), ("community", "review", "entity_id"), ("check", "check", "id"))
    result = {}
    for group, field, key in groups:
        index = {}
        for item in ctx[group + "_approvals"]:
            identity = item[field][key]
            _need(identity not in index)
            _trusted_dates(item)
            index[identity] = item
        result[group] = index

    for item in result["proof"].values():
        _need(item["capture"]["proof_id"] == item["proof"]["id"]
              and item["observation"]["capture_id"] == item["capture"]["id"])
    for item in result["entity"].values():
        _need(item["entity"]["provenance_id"] is not None
              and (item["entity"]["contact_id"] is not None or item["contact_observation_id"] is None))
    for identity, item in result["comparable"].items():
        ids = [ref["proof_id"] for ref in item["evidence"]]
        row = item["comparable"]
        _need(len(set(ids)) == len(ids) and set(ids) <= set(row["evidence_ids"]))
        result["comparable"][identity] = {**item, "comparable": {**row, "evidence_ids": sorted(row["evidence_ids"])}}
    for item in result["alias"].values():
        _need(item["alias"]["alias_id"] != item["alias"]["canonical_id"])
    for item in result["community"].values():
        _need(item["thread"]["proof_id"] != item["rules"]["proof_id"]
              and item["thread"]["observation_id"] != item["rules"]["observation_id"])
    title = ctx["target_title_approval"]
    if title is not None:
        _trusted_dates(title)
        _appid(title["app_id"])
        _public_text(title["title"])
        _valid_provenance(title["provenance"])
    return result


def _approved(table, identity, field, row, as_of):
    item = table.get(identity)
    return item if item and item["approved_at"] <= as_of and item[field] == row else None


def _matching_evidence(usable, proof_id, revision):
    proof = usable.get(proof_id)
    return proof if proof and proof["observation_id"] == revision else None


def _evidence(usable, reference):
    return _matching_evidence(usable, reference["proof_id"], reference["observation_id"]) if reference else None


def _suppression(ctx, approvals):
    entities = set(ctx["suppressed_entities"])
    proofs = set(ctx["suppressed_proofs"])
    aliases = [item["alias"] for item in approvals["alias"].values() if item["approved_at"] <= ctx["now"]]
    groups = {}
    for alias in aliases:
        original, canonical = alias["alias_id"], alias["canonical_id"]
        groups.setdefault(original, set()).add(canonical)
        groups.setdefault(canonical, set()).add(original)
    pending = list(entities)
    for identity in pending:
        additions = groups.get(identity, set()) - entities
        entities.update(additions)
        pending.extend(additions)
    proofs.update(alias["evidence_id"] for alias in aliases if alias["alias_id"] in entities)
    for identity in entities:
        item = approvals["entity"].get(identity)
        if item and item["approved_at"] <= ctx["now"]:
            proofs.update(item["entity"][key] for key in ("provenance_id", "contact_id") if item["entity"][key])
    for item in approvals["relation"].values():
        if item["approved_at"] <= ctx["now"] and item["relation"]["entity_id"] in entities:
            proofs.add(item["relation"]["proof_id"])
    return entities, proofs


def _project_title(target, approval, usable, as_of):
    provenance = target["title_provenance"]
    if (approval and provenance and approval["approved_at"] <= as_of and approval["app_id"] == target["app_id"]
            and approval["title"] == target["title"] and approval["provenance"] == provenance):
        if provenance["origin"] == "user_supplied":
            return {"title": target["title"], "title_status": "unverified"}
        proof = _evidence(usable, provenance["evidence"])
        if (proof and proof["kind"] == "steam_app" and proof["source"] == "steam"
                and proof["url"] == _steam(target["app_id"])):
            return {"title": target["title"], "title_status": "verified"}
    return {"title": None, "title_status": "withheld"}
