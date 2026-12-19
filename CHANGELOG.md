# Changelog

## 0.0.5b0

- With `cloud-idaas-core>=0.0.10b0`, expose validated EIAM error codes and request IDs, including `X-IDaaS-Request-Id`. A gateway 200 response with `code=401` and no token payload maps to a 401 client error.
- **Migration** — Use `status_code` or `classify_error(exc)` for routing failures. A service code such as `service_unavailable` can replace a fallback such as `HTTP_503`. Let Core retry default-scope warmup up to three times on throttling or transient failures. Account for network time and backoff at startup. The plugin adds no retry loop.
- Preserve the exact User-Agent selected before signing through final dispatch with Tea OpenAPI 0.4.8 and 0.4.9. Keep ACS3 signing, other clients and shared Core requests isolated. No Tea pin or tighter dependency range is required.
- The independent `latest` regression in `idaas-sdk-integration-tests/harness/tea_latest.py` resolves the newest compatible stable Tea version and records the version loaded, alongside both fixed versions.

## 0.0.4b0

- Standardize User-Agent with the initiating SDK first, independent package versions, runtime and OS details, and a 512-byte header budget.
- Require cloud-idaas-core 0.0.10b0 for primary SDK identification.
- Sanitize diagnostic labels and fall back safely for invalid overrides; keep shared Core token requests isolated from downstream components.
- Send the IDaaS User-Agent without the official Alibaba Cloud client prefix.

- Pass safe Retry-After information through EIAM errors to Core 0.0.9b0.

- Require Core 0.0.9b0 or later.
- Require Alibaba Cloud EIAM SDK 2.17.3 or later to decode `IssuedTokenType` when present and preserve both OAuth token type fields.
- Support Python 3.9 annotations and actual Tea/Dara HTTP status fields.
- Preserve bounded service diagnostic identifiers and sanitized messages while detaching raw exception causes and contexts; discard arbitrary credential-chain exception text.
- Use Core's resolved HTTPS proxy settings for EIAM token requests. Set `useHttpsProxy=false` to force a direct connection.
- EIAM transport failures still use `CredentialException`. If your retry or alerting logic matches `PluginRequestFailed` exactly, update it to handle the relevant codes for recognized failures:

  - Timeouts: `ConnectTimeOut`, `ReadTimeOut`
  - TLS: `TlsError`
  - Proxy: `ProxyConnectError`, `ProxyError`
  - DNS and connection failures: `DnsResolutionError`, `ConnectionRefused`, `ConnectError`

  Unclassified transport failures still use `PluginRequestFailed`. Transport failures without an HTTP response have no `status_code` or `request_id`.
- Add generated-model, Core entry point, and packaging regressions and gate tag publishing on quality checks.
