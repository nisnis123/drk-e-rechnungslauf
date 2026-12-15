import assert from 'node:assert/strict';
import test from 'node:test';
import { createFetch } from 'ofetch';
import { activityFetch } from '../utils/activityFetch.ts';

function tracker() {
  const active = new Set();
  const started = [];
  return { active, started, begin(label, kind) {
    const operation = { label, kind };
    active.add(operation); started.push(operation);
    return { finish() { active.delete(operation); } };
  } };
}

test('concurrent reads and writes remain visible until each body is read', async () => {
  const state = tracker(), complete = [];
  const fetcher = activityFetch(createFetch({ fetch: () => new Promise(resolve => complete.push(resolve)) }), state.begin);
  const read = fetcher('/api/v1/invoices/1');
  const write = fetcher('/api/v1/inbox/documents/1/invoice', { method: 'POST', body: { version: 3 }, retry: 0 });
  assert.deepEqual(state.started.map(item => item.kind), ['read', 'write']);
  complete[1](new Response('{"invoice_id":1}', { headers: { 'content-type': 'application/json' } }));
  assert.deepEqual(await write, { invoice_id: 1 });
  assert.equal(state.active.size, 1);
  complete[0](new Response('{}', { headers: { 'content-type': 'application/json' } }));
  await read;
  assert.equal(state.active.size, 0);
});

test('errors and cancellation always finish activity and do not replay a write', async () => {
  const state = tracker(); let calls = 0;
  const fetcher = activityFetch(createFetch({ fetch: async () => { calls++; throw new DOMException('Aborted', 'AbortError'); } }), state.begin);
  await assert.rejects(fetcher('/api/v1/inbox/documents/1/invoice', { method: 'POST', retry: 0 }));
  assert.equal(calls, 1);
  assert.equal(state.active.size, 0);
  assert.equal(state.started.length, 1);
});

test('raw/create keep headers and request options; unrelated fetches do not show private activity', async () => {
  const state = tracker(); let received;
  const original = createFetch({ fetch: async (url, options) => {
    received = { url, options };
    return new Response('{}', { status: 200, headers: { 'content-type': 'application/json' } });
  } });
  const fetcher = activityFetch(original, state.begin);
  const response = await fetcher.create({ headers: { 'If-Match': '7' } }).raw('/api/v1/budgets/1', { method: 'PUT', retry: 0, credentials: 'same-origin' });
  assert.equal(response.status, 200);
  assert.equal(received.options.headers.get('If-Match'), '7');
  assert.equal(received.options.credentials, 'same-origin');
  assert.equal(state.started.length, 1);
  assert.equal(state.active.size, 0);
  await fetcher('https://example.invalid/public');
  assert.equal(state.started.length, 1);
  assert.equal(fetcher.native, original.native);
});
