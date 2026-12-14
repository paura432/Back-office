// Unit tests for src/services/knowledge.ts (sales knowledge assistant).
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { askKnowledge, errorMessage, questionProblem, splitSource } from '../src/services/knowledge.ts';

const reply = (status: number, body: unknown) =>
  (async () => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })) as typeof fetch;

test('sends the trimmed question and returns the answer', async () => {
  let sent: { url: string; init?: RequestInit } | undefined;
  const fetchImpl = (async (url: string, init?: RequestInit) => {
    sent = { url, init };
    return new Response(JSON.stringify({ answer: ' 30 días. \nFuente: Política de Devoluciones ' }), { status: 200 });
  }) as typeof fetch;
  const result = await askKnowledge('  ¿Ventana de devolución?  ', fetchImpl);
  assert.deepEqual(result, { ok: true, answer: '30 días. \nFuente: Política de Devoluciones' });
  assert.equal(sent?.url, '/api/knowledge/query');
  assert.equal(sent?.init?.method, 'POST');
  assert.equal(sent?.init?.body, JSON.stringify({ question: '¿Ventana de devolución?' }));
});

test('a failed call is an error message, never an empty answer', async () => {
  const unavailable = await askKnowledge('¿Ventana?', reply(503, { detail: 'Knowledge base unavailable' }));
  assert.equal(unavailable.ok, false);
  assert.match(!unavailable.ok ? unavailable.message : '', /no está disponible/);
  const crash = await askKnowledge('¿Ventana?', reply(500, {}));
  assert.deepEqual(crash, { ok: false, message: errorMessage(500) });
  const network = await askKnowledge('¿Ventana?', (async () => { throw new TypeError('offline'); }) as typeof fetch);
  assert.equal(network.ok, false);
});

test('an empty or malformed 200 answer is an error', async () => {
  for (const body of [{ answer: '' }, { answer: '   ' }, {}, { answer: 3 }, null]) {
    const result = await askKnowledge('¿Ventana?', reply(200, body));
    assert.equal(result.ok, false, JSON.stringify(body));
  }
});

test('invalid questions are not sent', async () => {
  let called = false;
  const fetchImpl = (async () => { called = true; return new Response('{}'); }) as typeof fetch;
  assert.equal((await askKnowledge('  a ', fetchImpl)).ok, false);
  assert.equal((await askKnowledge('x'.repeat(1001), fetchImpl)).ok, false);
  assert.equal(called, false);
  assert.equal(questionProblem('¿Qué SLA tenéis?'), null);
});

test('splits the closing source line from the answer body', () => {
  assert.deepEqual(splitSource('La ventana es de 30 días.\nFuente: Política de Devoluciones › Ventana de devolución estándar'), {
    body: 'La ventana es de 30 días.',
    source: 'Política de Devoluciones › Ventana de devolución estándar',
  });
  assert.deepEqual(splitSource('Texto.\n**Fuente:** SLA de Entrega'), { body: 'Texto.', source: 'SLA de Entrega' });
  assert.deepEqual(splitSource('Sin fuente al final.'), { body: 'Sin fuente al final.', source: null });
});
