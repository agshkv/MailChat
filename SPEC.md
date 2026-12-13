# MailChat — MVP

Native iOS SwiftUI mail-based messenger. No proprietary backend in MVP.

## Transport
- Mail.ru: IMAP imap.mail.ru:993, SMTP smtp.mail.ru:465.
- Yandex: IMAP imap.yandex.ru:993, SMTP smtp.yandex.ru:465.
- TLS with standard certificate validation; no bypass of certificate errors.
- Dedicated mail accounts and provider-issued app passwords, stored in Keychain only.
- Send MIME messages with unique Message-ID; deduplicate incoming messages; keep a persistent outbox; do not delete user mail.
- Foreground synchronization initially. Background delivery is not guaranteed by iOS.
- Distinguish queued, accepted by SMTP, and confirmed received; never claim delivered without acknowledgement.

## UI
- Chat list, conversation bubbles, account setup, diagnostics, light/dark system appearance, Russian and English localization.
- First build tests endpoint reachability; subsequent build implements authenticated transport.

## Security
- TLS is transport encryption, not end-to-end encryption. Do not send sensitive messages in the initial transport test. Add audited E2EE before production use.
- No credentials or message contents in logs, source control or CI.

## Acceptance
- Two dedicated accounts exchange text in both directions on two iPhones.
- Verify SMTP and IMAP independently on mobile data during actual allowlist restrictions; website accessibility alone is insufficient.
- Record operator, date, and anonymized connection outcome.
- CI builds unsigned simulator app; physical installation needs Apple signing.
