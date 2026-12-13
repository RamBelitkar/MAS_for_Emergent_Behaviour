# Network Security

**Status:** Implemented (M6: Ed25519 identities, signed envelopes and Hello, allow-list, optional mutual TLS; M5: local API token)

## 1. Purpose and scope

Authentication, encryption and trust boundaries for town↔town, town→observer, controller→town and Electron→local service traffic. The threat model is a university lab LAN: the goal is to prevent accidents and casual interference (wrong run, stray machine, someone on the same network) and to keep research data trustworthy, not to defend against a determined attacker.

## 2. Trust boundaries

```text
 ┌──── PC (one town) ─────────────────────────┐
 │ Electron renderer  ──(IPC, validated)──► main
 │ main ──(127.0.0.1 HTTP, per-launch token)──► town service
 │ town service ──(localhost or LAN)──► model server
 └───────────────────────┬────────────────────┘
                         │ TLS + signed envelopes, allow-listed keys
                     other towns / observer / controller
```

| Boundary | Risk | Control |
|---|---|---|
| Renderer → main | renderer compromise via displayed agent text (agent messages are untrusted text) | `contextIsolation`, no `nodeIntegration`, narrow preload API, CSP, render text as text (never HTML) |
| Main → local service | other local programs calling the API | bind `127.0.0.1`, random bearer token per launch passed via env |
| Town ↔ town | wrong/foreign peer, tampering, replay | TLS, Ed25519 signatures, allow-list, `simulation_id` check, idempotency keys |
| Controller → town / node agent | unauthorised start/stop or config push | controller key allow-list; node agent accepts only resolved configs signed by controller |
| Town → model server | other machines using GPUs | model server bound to localhost or firewall to allowed IPs |
| Model output → system | prompt injection via agent messages trying to break the schema | strict schema validation; output never executed; actions limited to catalogue |

## 3. Identities and keys

- Each town, the observer and the controller have an **Ed25519 key pair** (`python -m mas.keys new --id town-a`). Private keys in `keys/` (git-ignored, file mode 600).
- Public keys are listed in configs (`peers[].public_key`, `observer.public_key`, `allowed_controllers`).
- TLS certificates: a small lab CA created by `mas.keys ca`; each machine gets a cert for its IP/hostname. Peers verify the CA. (Self-signed + pinned is acceptable for stage 1.)

## 4. Message authentication

- Every envelope is signed over canonical JSON (sorted keys, no whitespace) excluding `signature`.
- Receiver verifies the signature against the configured key for `from_town` — TLS alone is not enough because it does not prove which town sent a stored message later.
- Replay: `simulation_id` must match the current run; `idempotency_key` already processed is dropped; envelopes older than `max_age_ticks` relative to sender's last heartbeat are rejected.
- Observer stores envelopes with signatures, so datasets can be verified later.

## 5. What is never accepted from the network

- Code, scripts, prompt templates, or file paths.
- Config changes except a signed resolved config from the controller to the node agent before start.
- Direct state writes. All incoming requests go through the World Engine's validation.

## 6. Secrets

- Keys for a secured lab model server only in environment variables on the machine that uses them; never in configs, events or logs (log redaction filter for known key patterns).
- Resolved configs and manifests redact secret fields.

## 7. Data protection

Simulation data contains no personal data of real people. Operators' names are not recorded; operator actions are logged as `actor: operator`. If human participants ever interact with agents (not planned), that needs ethics approval and a separate design.

## 8. Config keys

```yaml
security:
  tls: { ca: keys/lab-ca.crt, cert: keys/town-a.crt, key: keys/town-a.key }
  identity_key: keys/town-a.ed25519
  require_signatures: true
  max_age_ticks: 1000
  local_api_token_env: MAS_LOCAL_TOKEN
```

## 9. Implementation notes

`mas/net/signing.py` (PyNaCl), `mas/keys/cli.py`, TLS via Python `ssl` contexts in `websockets`. Electron security settings in [README_ELECTRON_APP](../06-desktop/README_ELECTRON_APP.md).

M6 as built: `mas/net/signing.py` (canonical JSON, Ed25519 via PyNaCl, key files written with mode 600 plus a `.pub` file; peers may reference `ed25519:file:<path>`), `python -m mas.keys new|show --id town-a [--dir keys]` (`keys/` is git-ignored). Every envelope and the Hello are signed; the receiver checks the signature, `simulation_id`, `to_town` and the sender's pinned key before anything else. Mutual TLS: set `security.tls: {ca, cert, key}` and use `wss://` peer URLs; both sides must present a certificate from the lab CA (`tests/integration/test_network.py` creates one with `openssl`). Identity still comes from the signed Hello, so TLS adds confidentiality, not trust.

## 10. Acceptance criteria

- A peer with an unknown key cannot connect.
- A modified envelope is rejected.
- An envelope from a previous run is rejected.
- Local API without the token returns 401.

## 11. Open questions

- Is mutual TLS (client certs) needed in addition to signatures? Proposed: yes in stage 2; signatures alone in stage 1.
