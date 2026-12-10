from copy import deepcopy
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import runpy
import unittest

PACKAGE = Path(__file__).resolve().parents[1]
SOURCE = PACKAGE / "src/gamecrowds/dossier.py"
SPEC = spec_from_file_location("_candidate_dossier", SOURCE)
DOSSIER = module_from_spec(SPEC)
SPEC.loader.exec_module(DOSSIER)
RELEASE = runpy.run_path(str(PACKAGE / "tools/release.py"))
FIXTURES = RELEASE["read_dossier_fixtures"](PACKAGE)
CASES = json.loads(FIXTURES["cases.synthetic.json"])["cases"]
GOLD = {
    row["id"]: {key: item for key, item in row.items() if key != "id"}
    for row in json.loads(FIXTURES["expected.synthetic.json"])["cases"]
}
BARE, FULL = (next(row for row in CASES if row["id"] == name)
              for name in ("barty-unverified", "exact-evidence-export"))
REJECTED = {"error": "invalid_input"}


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode()


def reverse(obj):
    if isinstance(obj, list):
        return [reverse(item) for item in reversed(obj)]
    if isinstance(obj, dict):
        return {key: reverse(value) for key, value in reversed(list(obj.items()))}
    return obj


def add_cases(test_class):
    def feature(case):
        def check(self):
            envelope = (case["envelope_text"].encode() if "envelope_text" in case
                        else encode(case["envelope"]))
            self.assertEqual(DOSSIER.project_dossier(envelope, case["context"]), GOLD[case["id"]])
            if case["shuffle"]:
                self.assertEqual(DOSSIER.project_dossier(encode(reverse(case["envelope"])),
                                                         reverse(case["context"])), GOLD[case["id"]])
        return check
    assert len({item["id"] for item in CASES}) == len(GOLD)
    for item in CASES:
        setattr(test_class, "test_" + item["id"].replace("-", "_"), feature(item))
    return test_class


@add_cases
class DossierContract(unittest.TestCase):
    def test_raw_limits(self):
        data = encode(BARE["envelope"]).ljust(262144)
        self.assertEqual(DOSSIER.project_dossier(data, BARE["context"]), GOLD[BARE["id"]])
        rejects = [data + b" ", b"\xff", *(b"[" * x + b"null" + b"]" * x for x in (16, 17))]
        for bad in ("\\ud800", "\\u0000", "\\u0085"):
            rejects.append(data.rstrip().replace(encode(BARE["envelope"]["target"]["title"]),
                                                 ('"' + bad + '"').encode(), 1))
        for item in rejects:
            self.assertEqual(DOSSIER.project_dossier(item, BARE["context"]), REJECTED)

    def test_uri_limit(self):
        env = deepcopy(FULL["envelope"])
        prefix = "https://dossier.example.invalid/"
        observation = next(row for row in env["observations"] if (row["url"] or "").startswith(prefix))
        context = deepcopy(FULL["context"])
        approval = next(item for item in context["proof_approvals"]
                        if item["observation"]["id"] == observation["id"])
        observation["url"] = approval["observation"]["url"] = prefix.ljust(2048, "a")
        self.assertEqual(DOSSIER.project_dossier(encode(env), context), GOLD[FULL["id"]])
        observation["url"] += "a"
        self.assertEqual(DOSSIER.project_dossier(encode(env), context), REJECTED)

    def test_table_limits(self):
        for name, count in {"proofs": 256, "entities": 100, "relations": 512, "receipts": 64}.items():
            with self.subTest(table=name):
                env = deepcopy(FULL["envelope"])
                exemplar = env[name][0]
                while len(env[name]) < count:
                    identity = "cap:" + name + "-" + str(len(env[name]))
                    env[name].append({"id": identity, "kind": "identity"} if name == "proofs"
                                     else {**exemplar, "id": identity})
                self.assertIn("json", DOSSIER.project_dossier(encode(env), FULL["context"]))
                env[name].append({**exemplar, "id": "cap:extra"})
                self.assertEqual(DOSSIER.project_dossier(encode(env), FULL["context"]), REJECTED)

    def test_internal_parse_depth(self):
        def nested(depth):
            return b"[" * depth + b"null" + b"]" * depth

        value = DOSSIER._parse(nested(16))
        for _ in range(16):
            self.assertEqual(len(value), 1)
            value = value[0]
        self.assertIsNone(value)
        with self.assertRaises(DOSSIER._Invalid):
            DOSSIER._parse(nested(17))

    def test_numeric_precision_and_email(self):
        data = encode(BARE["envelope"])

        def version(token):
            return data.replace(b'"schema_version":1', b'"schema_version":' + token, 1)

        self.assertEqual(DOSSIER.project_dossier(version(b"1e" + b"0" * 4500), BARE["context"]),
                         GOLD[BARE["id"]])
        self.assertEqual(DOSSIER.project_dossier(version(b"0.99999999999999999"), BARE["context"]),
                         REJECTED)
        env = deepcopy(FULL["envelope"])
        env["relations"][0]["fit_note"] = "Ask sample@example.invalid"
        self.assertEqual(DOSSIER.project_dossier(encode(env), FULL["context"]), REJECTED)

    def test_invalid_detached_tuple_and_no_input_mutation(self):
        context = deepcopy(FULL["context"])
        self.assertEqual(DOSSIER.project_dossier(encode(FULL["envelope"]), context), GOLD[FULL["id"]])
        self.assertEqual(context, FULL["context"])
        for variant in ("duplicate", "rebound", "impossible_day"):
            configured = deepcopy(context)
            approvals = configured["proof_approvals"]
            if variant == "duplicate":
                approvals.append(approvals[0])
            elif variant == "rebound":
                approvals[0]["observation"]["capture_id"] = "capture:wrong"
            else:
                approvals[0]["approved_at"] = "2026-02-30T00:00:00Z"
            self.assertEqual(DOSSIER.project_dossier(encode(FULL["envelope"]), configured),
                             {"error": "invalid_context"})
