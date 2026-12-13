# MailChat: resilient transport architecture

## Product
Mail-first chat client, optional local peer transport, no mandatory proprietary backend for native mail. Web is a separate client and requires a trusted local or hosted HTTPS bridge for IMAP/SMTP. A web bridge is not a solution to allowlist access unless independently reachable.

## Delivery model
A message has a UUID, sender and recipient identity, creation time, payload, protocol version. Identity is distinct from transport addresses. A verified contact can advertise multiple addresses. Never silently send plaintext after an encryption failure.
Transport acceptance is not recipient delivery. Only authenticated recipient acknowledgement establishes delivery; read status is separate. Deduplicate by authenticated sender identity plus message ID. Retries can duplicate transport delivery; receivers must be idempotent.
Persist outbox before network attempt. Retry transient errors with backoff; stop on permanent errors. Ambiguous SMTP acceptance must be shown as uncertain, not as definite failure.
Use separate adapters for mail, local Wi-Fi/BLE, and opt-in relay. Ordinary email interoperability is explicitly unencrypted unless compatible encryption is negotiated. No relay of plaintext; require authenticated encrypted envelopes, consent, expiry, quotas, hop limits and abuse controls. Do not put credentials in the repository or browser storage. Do not implement custom cryptography.
## Phases
0.2: dedicated test mailboxes; direct native authenticated SMTP/IMAP and a local web bridge; round-trip tests. 0.3: audited E2EE and identity verification. 0.4: address discovery and fallback. 0.5: local peer transport. 0.6: opt-in relay after security review.
## Acceptance
Two phones exchange messages, offline queue survives restart, duplicate messages are suppressed, UI never falsely claims delivery. Test actual operator restrictions separately. iOS background relay and notifications are not guaranteed.

## Web mailbox replication (0.5)

A bridge owns a local SQLite replica. Two bridges never share a database, cookie, password or pairing code. They independently authenticate to the same mailbox. The mailbox is the durable exchange point. An iPhone browser needs a trusted bridge to speak IMAP/SMTP, but it can use a separate bridge while the desktop is off.

- INBOX holds received messages. MailChat-Sent is a private IMAP folder for copies of SMTP-accepted messages. Archive writes use IMAP APPEND only. A durable upload record and the SMTP result commit together. Before retrying, look up Message-ID in the archive. Losing the APPEND response never triggers an SMTP retry.
- A per-account, per-folder UID cursor is valid only for its UIDVALIDITY. Commit each page with its cursor. Replaying a page is safe. Incoming keys use the full Message-ID scoped to owner and peer. Outgoing keys use UUIDs compatible with 0.4. The two key formats are disjoint. UID and local sequence are not message identities. Date and message ID give a deterministic order, subject to clock skew.
- The opt-in device snapshot is read-only when disconnected. IndexedDB stores one account's history. The service worker caches only a static shell without credentials or bridge token. Recover the live session on reconnect. An expired session requires authentication. Local deletion is not synchronized. No tombstones or remote delete operations exist.

### Security boundary for a future encrypted protocol

The current v1 Envelope is a decoded mail record. Addresses and IMAP folder membership are not authenticated device identities. Unknown protocol versions must not be interpreted as v1. Keep IMAP pagination, idempotent storage and retries independent of content interpretation. For a future protocol, sync opaque authenticated ciphertext and decrypt only at endpoints using an audited protocol. Never send or archive a plaintext fallback. Use verified sender identity and logical message ID for replay protection.

Device enrollment will require an existing trusted device to verify a new device key using an independent channel, approve a scoped encrypted history transfer, and support revocation and key rotation. Do not copy private keys or app passwords via IMAP, service workers or browser storage. The existing LAN access code authorizes bridge access only. It grants no cryptographic trust. These cryptographic operations and device enrollment are not implemented.
