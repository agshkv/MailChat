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
