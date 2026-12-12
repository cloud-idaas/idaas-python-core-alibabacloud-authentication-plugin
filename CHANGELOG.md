# Changelog

## Unreleased (0.0.4b0)

- Pass safe Retry-After information through EIAM errors to Core 0.0.9b0. Core 0.0.8b0 continues to use its existing error handling.

- Require cloud-idaas-core 0.0.8b0 or later.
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
