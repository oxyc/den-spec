# Security policy

## Reporting a vulnerability

Report it privately through GitHub's security advisories: on this repository, open **Security › Report a
vulnerability** (<https://github.com/oxyc/den-spec/security/advisories/new>). Please do not open a public issue,
pull request or discussion for it.

Name the specification and section, what an attacker gains, and the assumptions it needs; a vector or a short
script that shows it is ideal. Den is maintained by one person, so allow a few days for a first reply. A fix to a
released format is a new version of it, which every implementation then adopts.

## Scope

den-spec defines formats, not running code. In scope is a flaw in a format's design that holds for any correct
implementation, in particular:

- **Library encryption** (`wire/library-v2.md`, later library versions): reading, forging, replaying or
  reordering rows without the library key, or the relay learning more than the spec says it may.
- **Pairing** (`wire/pairing-v1.md`): joining a library without the short code, or the relay learning a secret.
- **Sealed messages**: inbox (`wire/inbox-v1.md`), play results, playback receipts, wake-controller identifiers.
- **Recovery codes** (`wire/recovery-code.md`): recovering a library key without the code, or linking a stored
  entry to its library.
- **Assistant grants** (`wire/assistant-v1.md`): an assistant doing more than its grant allows, or a request that
  can be forged, replayed or read by den-edge.
- **Test vectors** that contain a real key, token or personal data.

## Out of scope

- A bug in one implementation of a format: report it to that repository ([den-core](https://github.com/oxyc/den-core),
  [den-edge](https://github.com/oxyc/den-edge), [den-hearth](https://github.com/oxyc/den-hearth),
  [den-mcp](https://github.com/oxyc/den-mcp)). If you are not sure which side is wrong, report it here.
- Metadata a format deliberately leaves visible to the relay (sizes, timing, identifiers), where the spec says so.
