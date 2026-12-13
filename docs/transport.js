// Transport-independent prototype; no real network adapters in this file.
export class DeliveryRouter {
  constructor(adapters = []) { this.adapters = adapters; }
  async attempt(message) {
    for (const adapter of this.adapters) {
      if (!(await adapter.available(message))) continue;
      // Adapter exceptions deliberately propagate: uncertain sends must not
      // automatically fall back to another channel.
      const result = await adapter.send(message);
      if (result.state === 'unavailable') continue;
      if (!['accepted','uncertain','rejected'].includes(result.state)) throw new Error('Invalid transport state');
      return { ...result, channel: adapter.id };
    }
    return {state:'queued', channel:null};
  }
}
export function newMessage(recipient, text) {
  return {version:1,id:crypto.randomUUID(),recipient,text,createdAt:new Date().toISOString()};
}
