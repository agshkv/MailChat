import test from 'node:test';
import assert from 'node:assert/strict';
import { DeliveryRouter, newMessage } from '../docs/transport.js';

const adapter = state => ({
  id: 'mail',
  available: async () => true,
  send: async () => ({state})
});

test('only unavailable permits fallback', async () => {
  const fallback = {...adapter('accepted'), id: 'other'};
  for (const state of ['accepted', 'rejected', 'uncertain', 'unavailable']) {
    const result = await new DeliveryRouter([adapter(state), fallback]).attempt({});
    assert.equal(result.channel, state === 'unavailable' ? 'other' : 'mail');
  }
  assert.equal((await new DeliveryRouter().attempt({})).state, 'queued');
});

test('unknown outcome and errors stop routing', async () => {
  const broken = {...adapter('accepted'), send: async () => { throw Error('timeout'); }};
  for (const first of [broken, adapter('delivered')]) {
    await assert.rejects(new DeliveryRouter([first, adapter('accepted')]).attempt({}));
  }
});

test('distinct ids even for identical content', () => {
  assert.notEqual(newMessage('peer', 'a').id, newMessage('peer', 'a').id);
});
