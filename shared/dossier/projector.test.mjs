import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { projectDossier } from './projector.ts';

const load = (name) => JSON.parse(readFileSync(new URL('./v1/' + name, import.meta.url)));
const cases = load('cases.synthetic.json').cases;
const gold = new Map(load('expected.synthetic.json').cases.map(({id, ...result}) => [id, result]));
const encoded = (value) => Buffer.from(JSON.stringify(value));
const rejected = {error: 'invalid_input'};

function reversed(value) {
  if (Array.isArray(value)) return value.map(reversed).reverse();
  if (value && typeof value === 'object') {
    return Object.fromEntries(Object.entries(value).reverse().map(([key, item]) => [key, reversed(item)]));
  }
  return value;
}

assert.equal(new Set(cases.map(({id}) => id)).size, gold.size);
for (const item of cases) {
  test(item.id, () => {
    const bytes = 'envelope_text' in item ? Buffer.from(item.envelope_text) : encoded(item.envelope);
    assert.deepEqual(projectDossier(bytes, item.context), gold.get(item.id));
    if (item.shuffle) assert.deepEqual(projectDossier(encoded(reversed(item.envelope)), reversed(item.context)), gold.get(item.id));
  });
}

const bare = cases.find(({id}) => id === 'barty-unverified');
const full = cases.find(({id}) => id === 'exact-evidence-export');
test('envelope bytes and malformed text limits', () => {
  const bytes = encoded(bare.envelope);
  const exact = Buffer.concat([bytes, Buffer.alloc(262144 - bytes.length, 32)]);
  assert.deepEqual(projectDossier(exact, bare.context), gold.get(bare.id));
  for (const bad of [Buffer.concat([exact, Buffer.from(' ')]), Buffer.from([0xff]),
    Buffer.from(JSON.stringify({...bare.envelope, target: {...bare.envelope.target, title: '\ud800'}})),
    ...['\u0000', '\u0085'].map((title) => encoded({...bare.envelope, target:{...bare.envelope.target,title}})),
    ...[16, 17].map((depth) => Buffer.from('['.repeat(depth) + 'null' + ']'.repeat(depth)))]) {
    assert.deepEqual(projectDossier(bad, bare.context), rejected);
  }
});

test('maximum URI accepted and one more byte rejected', () => {
  const envelope = structuredClone(full.envelope);
  const observation = envelope.observations.find(({url}) => url?.startsWith('https://dossier.example.invalid/'));
  const origin = 'https://dossier.example.invalid/';
  const context = structuredClone(full.context);
  const exact = context.proof_approvals.find((tuple) => tuple.observation.id === observation.id);
  exact.observation.url = observation.url = origin + 'a'.repeat(2048 - origin.length);
  assert.deepEqual(projectDossier(encoded(envelope), context), gold.get(full.id));
  observation.url += 'a';
  assert.deepEqual(projectDossier(encoded(envelope), context), rejected);
});

test('exact supported page count and one extra for each approved table cap', () => {
  for (const [name, count] of Object.entries({proofs: 256, entities: 100, relations: 512, receipts: 64})) {
    const envelope = structuredClone(full.envelope);
    const exemplar = envelope[name][0];
    const more = (n) => ({...exemplar, id: `cap:${name}-${n}`});
    if (name === 'proofs') envelope.proofs.push(...Array.from({length: count - envelope.proofs.length},
      (_, i) => ({id: more(i).id, kind: 'identity'})));
    else while (envelope[name].length < count) envelope[name].push(more(envelope[name].length));
    assert.ok('json' in projectDossier(encoded(envelope), full.context), name);
    envelope[name].push(more(count + 1));
    assert.deepEqual(projectDossier(encoded(envelope), full.context), rejected, name);
  }
});

test('both read-free shape tables are compiled from the canonical schema', () => {
  const definitions = load('schema.json').$defs;
  const compiled = Object.create(null);
  function compile(rule) {
    if (rule.$ref) {
      const name = rule.$ref.split('/').at(-1);
      if (!Object.hasOwn(compiled, name)) compiled[name] = compile(definitions[name]);
      return ['ref', name];
    }
    if (rule.anyOf) return ['one', rule.anyOf.map(compile)];
    if (rule.enum || 'const' in rule) return ['enum', rule.enum ?? [rule.const]];
    switch (rule.type) {
      case 'object':
        return ['obj', Object.fromEntries(Object.entries(rule.properties).map(([name, sub]) => [name, compile(sub)]))];
      case 'array': return ['array', rule.maxItems, rule.uniqueItems ?? false, compile(rule.items)];
      case 'string': return ['str', rule.minLength, rule.maxLength, rule.pattern ?? null];
      case 'integer': return ['int', rule.minimum, rule.maximum];
      case 'boolean': return ['bool'];
      case 'null': return ['null'];
      default: throw new Error('Unsupported input shape type');
    }
  }
  for (const name of ['envelope', 'context']) compile({$ref: '#/$defs/' + name});
  const ts = readFileSync(new URL('./projector.ts', import.meta.url), 'utf8');
  const py = readFileSync(new URL('../../oss/gamecrowds/src/gamecrowds/dossier.py', import.meta.url), 'utf8');
  assert.deepEqual(JSON.parse(ts.split('/* shape-start */')[1].split('/* shape-end */')[0]), {...compiled});
  assert.deepEqual(JSON.parse(py.split("_SHAPES = json.loads(r'''")[1].split("''')")[0]), {...compiled});
});

test('raw numeric precision and direct email stay outside output', () => {
  const data = JSON.stringify(bare.envelope);
  const version = (token) => Buffer.from(data.replace('"schema_version":1', '"schema_version":' + token));
  assert.deepEqual(projectDossier(version('1e' + '0'.repeat(4500)), bare.context), gold.get(bare.id));
  assert.deepEqual(projectDossier(version('0.99999999999999999'), bare.context), rejected);
  const envelope = structuredClone(full.envelope);
  envelope.relations[0].fit_note = 'Ask sample@example.invalid';
  assert.deepEqual(projectDossier(encoded(envelope), full.context), rejected);
});

test('invalid detached tuples fail without echoing data or modifying the input', () => {
  const unchanged = structuredClone(full.context);
  const result = projectDossier(encoded(full.envelope), full.context);
  assert.deepEqual(result, gold.get(full.id));
  assert.deepEqual(full.context, unchanged);
  for (const invalidate of [
    (context) => context.proof_approvals.push(context.proof_approvals[0]),
    (context) => { context.proof_approvals[0].observation.capture_id = 'capture:wrong'; },
    (context) => { context.proof_approvals[0].approved_at = '2026-02-30T00:00:00Z'; },
  ]) {
    const context = structuredClone(unchanged);
    invalidate(context);
    assert.deepEqual(projectDossier(encoded(full.envelope), context), {error: 'invalid_context'});
  }
});
