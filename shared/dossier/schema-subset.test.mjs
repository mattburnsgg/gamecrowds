import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const load = (name) => JSON.parse(readFileSync(new URL('./v1/' + name, import.meta.url)));
const schema = load('schema.json');
const cases = load('cases.synthetic.json').cases;
const expectations = load('expected.synthetic.json').cases;
const keywords = new Set('$schema $defs $ref title description type properties required additionalProperties enum const anyOf items maxItems uniqueItems minimum maximum minLength maxLength pattern'.split(' '));

function audit(shape, root) {
  for (const key of Object.keys(shape)) assert.ok(keywords.has(key), 'Unsupported schema keyword: ' + key);
  if (shape.$ref) {
    assert.match(shape.$ref, /^#\/\$defs\/[A-Za-z0-9]+$/);
    assert.ok(Object.hasOwn(root.$defs, shape.$ref.split('/').at(-1)));
  }
  for (const sub of Object.values(shape.$defs ?? {})) audit(sub, root);
  for (const sub of Object.values(shape.properties ?? {})) audit(sub, root);
  for (const sub of shape.anyOf ?? []) audit(sub, root);
  if (shape.items) audit(shape.items, root);
}

function matches(value, shape, root = schema) {
  if (shape.$ref && !matches(value, root.$defs[shape.$ref.split('/').at(-1)], root)) return false;
  if (shape.enum && !shape.enum.some((option) => Object.is(value, option))) return false;
  if ('const' in shape && !Object.is(value, shape.const)) return false;
  if (shape.anyOf && !shape.anyOf.some((sub) => matches(value, sub, root))) return false;
  switch (shape.type) {
    case undefined: return true;
    case 'null': return value === null;
    case 'boolean': return typeof value === 'boolean';
    case 'integer': return Number.isInteger(value) && value >= shape.minimum && value <= shape.maximum;
    case 'string': {
      if (typeof value !== 'string') return false;
      const length = [...value].length;
      return length >= (shape.minLength ?? 0) && length <= (shape.maxLength ?? Infinity)
        && (!shape.pattern || new RegExp(shape.pattern, 'u').test(value));
    }
    case 'array':
      return Array.isArray(value) && value.length <= shape.maxItems
        && (!shape.uniqueItems || new Set(value).size === value.length)
        && value.every((item) => matches(item, shape.items, root));
    case 'object':
      return value !== null && typeof value === 'object' && !Array.isArray(value)
        && shape.required.every((name) => Object.hasOwn(value, name))
        && Object.entries(value).every(([name, item]) => Object.hasOwn(shape.properties, name)
          ? matches(item, shape.properties[name], root) : shape.additionalProperties !== false);
    default: throw new Error('Unsupported schema type');
  }
}

test('authoritative schema uses the explicit subset and rejects a nested keyword mutant', () => {
  assert.equal(schema.$schema, 'https://json-schema.org/draft/2020-12/schema');
  audit(schema, schema);
  const mutant = structuredClone(schema);
  mutant.$defs.envelope.properties.target.format = 'ignored-by-other-validators';
  assert.throws(() => audit(mutant, mutant), /Unsupported schema keyword: format/);
});

test('literal accepted envelope, context and output shapes validate independently', () => {
  const gold = new Map(expectations.map((expected) => [expected.id, expected]));
  for (const item of cases.filter(({id}) => 'json' in gold.get(id))) {
    assert.ok(matches(item.envelope, schema), item.id + ' envelope');
    assert.ok(matches(item.context, schema.$defs.context), item.id + ' context');
    assert.ok(matches(JSON.parse(gold.get(item.id).json), schema.$defs.output), item.id + ' output');
  }
});

test('independent shape mutants reject hidden fields, overflow, and malformed output', () => {
  const exemplar = cases.find(({id}) => id === 'exact-evidence-export');
  const output = JSON.parse(expectations.find(({id}) => id === exemplar.id).json);
  assert.equal(matches({...exemplar.envelope, now: exemplar.context.now}, schema), false);
  assert.equal(matches({...exemplar.context, audiences: ['private', 'private']}, schema.$defs.context), false);
  assert.equal(matches({...output, owner_scope: exemplar.context.owner_scope}, schema.$defs.output), false);
  assert.equal(matches({...output, status: 'launch-approved'}, schema.$defs.output), false);
  assert.equal(matches({...exemplar.envelope, proofs: Array(257).fill(exemplar.envelope.proofs[0])}, schema), false);
});

test('detached approval shapes are closed and projected title status is required', () => {
  const original = cases.find(({id}) => id === 'exact-evidence-export');
  const context = structuredClone(original.context);
  context.relation_approvals[0].relation.unapproved_extra = true;
  assert.equal(matches(context, schema.$defs.context), false);
  const envelope = {...original.envelope, proof_approvals: context.proof_approvals};
  assert.equal(matches(envelope, schema), false);
  const output = JSON.parse(expectations.find(({id}) => id === original.id).json);
  delete output.target.title_status;
  assert.equal(matches(output, schema.$defs.output), false);
});
