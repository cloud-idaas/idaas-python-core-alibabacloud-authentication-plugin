"""Run the real EIAM serializer and signing path with an offline HTTP boundary."""

import io
import json
import os
import socket
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from darabonba.core import DaraCore
from requests import exceptions as requests_errors
from Tea.core import TeaCore
from urllib3 import exceptions as urllib3_errors

from cloud_idaas.core import CacheException, ConfigException, CredentialException, IDaaSClientConfig, ServerException
from cloud_idaas.core import IDaaSCredentialProviderFactory as Factory
from cloud_idaas.core.config import UserAgentConfig
from cloud_idaas.provider.plugin import AlibabaCloudPluginCredentialProvider
from cloud_idaas.provider.plugin import alibaba_cloud_plugin_credential_provider as plugin_module


@pytest.fixture
def signing_credential(monkeypatch):
    credential = Mock()
    credential.get_credential.return_value = SimpleNamespace(
        type="access_key",
        access_key_id="offline-id",
        access_key_secret="offline-secret",
        security_token=None,
        provider_name="offline",
    )
    monkeypatch.setattr(plugin_module, "CredentialClient", lambda: credential)
    return credential


@pytest.fixture
def token_response_extensions():
    return {}


@pytest.fixture
def wire(monkeypatch, signing_credential, token_response_extensions):
    Factory.reset()
    requests = []

    def send(request, runtime):
        requests.append((request, runtime))
        return SimpleNamespace(
            status_code=200,
            headers={},
            body=io.BytesIO(
                json.dumps(
                    {
                        "TokenResponse": {
                            "AccessToken": "offline-access",
                            "ExpiresIn": 100,
                            "TokenType": "bearer",
                            **token_response_extensions,
                        }
                    }
                ).encode()
            ),
        )

    monkeypatch.setattr("alibabacloud_tea_openapi.client.DaraCore.do_action", send)
    yield requests
    Factory.reset()


def config(**http):
    return IDaaSClientConfig.from_dict(
        {
            "idaasInstanceId": "instance",
            "clientId": "client",
            "scope": "api|read",
            "openApiEndpoint": "eiam.cn-hangzhou.aliyuncs.com",
            "authnConfiguration": {"authnMethod": "PLUGIN", "pluginName": "alibabacloudPluginCredentialProvider"},
            "httpConfiguration": http,
        }
    )


@pytest.fixture
def vendor_session(monkeypatch, signing_credential):
    Factory.reset()
    session = Mock()
    session.send.return_value = SimpleNamespace(
        status_code=200,
        reason="OK",
        headers={"Content-Type": "application/json"},
        content=b'{"TokenResponse":{"AccessToken":"offline-access","ExpiresIn":100,"TokenType":"bearer"}}',
    )
    monkeypatch.setattr(DaraCore, "_get_session", Mock(return_value=session))
    yield session
    Factory.reset()


@pytest.mark.parametrize(
    ("http", "use_env", "environment_proxy", "expected_proxies"),
    [
        ({"useHttpsProxy": True, "httpsProxy": "http://explicit.invalid:8888"}, None, None,
         {"https": "http://explicit.invalid:8888"}),
        ({"useHttpsProxy": True, "httpsProxy": "http://explicit.invalid:8888"}, "true", "http://env.invalid:8888",
         {"https": "http://explicit.invalid:8888"}),
        ({"useHttpsProxy": False}, "true", "http://env.invalid:8888", {}),
        ({"useHttpsProxy": False, "httpsProxy": "http://explicit.invalid:8888"}, "true", "http://env.invalid:8888", {}),
        ({}, None, "http://env.invalid:8888", {}),
        ({}, "true", "http://env.invalid:8888", {"https": "http://env.invalid:8888"}),
    ],
)
def test_eiam_proxy_route_survives_factory_warmup_and_refresh(
    vendor_session, monkeypatch, http, use_env, environment_proxy, expected_proxies,
):
    for key in ("HTTPS_PROXY", "https_proxy", "IDAAS_USE_HTTPS_PROXY", "idaas_use_https_proxy"):
        monkeypatch.delenv(key, raising=False)
    if use_env:
        monkeypatch.setenv("IDAAS_USE_HTTPS_PROXY", use_env)
    if environment_proxy:
        monkeypatch.setenv("HTTPS_PROXY", environment_proxy)

    Factory.init_with_config(config(**http))
    provider = Factory.get_idaas_credential_provider()
    assert vendor_session.send.call_count == 1
    monkeypatch.setenv("HTTPS_PROXY", "http://changed.invalid:8888")
    provider.get_cached_result_supplier()._cached_value = None
    assert provider.get_credential().token_type == "Bearer"

    assert vendor_session.send.call_count == 2
    for call in vendor_session.send.call_args_list:
        assert call.kwargs["proxies"] == expected_proxies
        assert call.kwargs["allow_redirects"] is False
        assert call.kwargs["verify"] is True


@pytest.mark.parametrize("proxy", ["socks5://invalid.example", "http://[invalid"])
def test_eiam_invalid_proxy_fails_without_using_vendor_session(vendor_session, proxy):
    with pytest.raises(CacheException) as caught:
        Factory.init_with_config(config(useHttpsProxy=True, httpsProxy=proxy))
    assert caught.value.cause.error_code == "InvalidProxyConfiguration"
    vendor_session.send.assert_not_called()


def refused_connection():
    reason = urllib3_errors.NewConnectionError(None, "offline-diagnostic")
    reason.__cause__ = ConnectionRefusedError("offline-diagnostic")
    return reason


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (requests_errors.ConnectTimeout("offline-diagnostic"), "ConnectTimeOut"),
        (requests_errors.ReadTimeout("offline-diagnostic"), "ReadTimeOut"),
        (requests_errors.SSLError("offline-diagnostic"), "TlsError"),
        (requests_errors.ProxyError("offline-diagnostic"), "ProxyError"),
        (requests_errors.ProxyError(urllib3_errors.MaxRetryError(
            None, "/", urllib3_errors.ProxyError("offline-diagnostic", urllib3_errors.ConnectTimeoutError())
        )), "ProxyConnectError"),
        (requests_errors.ConnectionError(urllib3_errors.MaxRetryError(
            None, "/", urllib3_errors.NameResolutionError("offline.invalid", None, socket.gaierror())
        )), "DnsResolutionError"),
        (
            requests_errors.ConnectionError(urllib3_errors.NewConnectionError(None, "offline-diagnostic")),
            "ConnectError",
        ),
        (requests_errors.ConnectionError(refused_connection()), "ConnectionRefused"),
        (requests_errors.ConnectionError("offline-diagnostic"), "PluginRequestFailed"),
    ],
)
def test_eiam_transport_errors_keep_safe_codes_on_public_paths(vendor_session, monkeypatch, caplog, error, code):
    vendor_session.send.side_effect = error
    with pytest.raises(CacheException) as wrapped:
        Factory.init_with_config(config())
    monkeypatch.setattr(Factory, "get_client_config", lambda: config())
    with pytest.raises(CredentialException) as direct:
        AlibabaCloudPluginCredentialProvider().get_idaas_credential("api|read")

    assert vendor_session.send.call_count == 2
    for failure in (wrapped.value.cause, direct.value):
        assert isinstance(failure, CredentialException)
        assert failure.error_code == code
        assert failure.status_code is None and failure.request_id is None
        assert failure.cause is failure.__cause__ is failure.__context__ is None
        assert "offline-diagnostic" not in str(failure)
    assert "offline-diagnostic" not in caplog.text


def test_real_plugin_request_preserves_official_ua_and_adds_real_component_versions(wire):
    Factory.init_with_config(config(userAgentHostname="worker", userAgentApplicationName="app"))
    request, runtime = wire[0]
    headers = {key.lower(): value for key, value in request.headers.items()}
    value = headers["user-agent"]
    assert value.startswith("AlibabaCloud")
    for repository, distribution in (
        ("idaas-python-core-sdk", "cloud-idaas-core"),
        ("idaas-python-core-alibabacloud-authentication-plugin", "cloud-idaas-core-alibabacloud-authentication-plugin"),
    ):
        component = "/".join(UserAgentConfig.component(repository, distribution))
        assert component.endswith("unknown") is False
        assert value.count(component) == 1
    assert "hostname/worker" in value and "app/app" in value
    assert sum(key.lower() == "user-agent" for key in request.headers) == 1
    assert runtime["connectTimeout"] == 5000 and runtime["readTimeout"] == 10000
    assert Factory.get_idaas_credential_provider().get_credential().token_type == "Bearer"
    assert len(wire) == 1


def test_plugin_hostname_disable_and_existing_custom_ua_semantics(wire):
    Factory.init_with_config(config(userAgentHostnameEnabled=False, userAgentHostname="ignored", userAgent="custom/2"))
    value = wire[0][0].headers["user-agent"]
    assert value.startswith("AlibabaCloud") and value.endswith("custom/2")
    assert "hostname/" not in value


def test_plugin_missing_or_invalid_token_type_is_not_repaired():
    source = SimpleNamespace(
        access_token="token", expires_in=100, expires_at=None, token_type=None, issued_token_type=None
    )
    result = AlibabaCloudPluginCredentialProvider()._convert_idaas_token_response(source)
    import time

    with pytest.raises(CredentialException):
        result.validate(time.time())


def test_plugin_invalid_source_header_is_rejected_before_http(wire):
    with pytest.raises(ConfigException):
        Factory.init_with_config(config(userAgentHostname="bad\r\nX-Injected: value"))
    assert not wire


def test_retry_hint_survives_the_plugin_tea_and_core_error_boundaries(wire, monkeypatch):
    from cloud_idaas.core import CacheException
    _retry_hint = pytest.importorskip("cloud_idaas.core.http._retry_hint")

    monkeypatch.setattr(_retry_hint.time, "monotonic", lambda: 100.0)

    def unavailable(*args, **kwargs):
        return SimpleNamespace(
            status_code=503, headers={"Retry-After": "120"}, body=io.BytesIO(b"not a JSON response")
        )

    monkeypatch.setattr("alibabacloud_tea_openapi.client.DaraCore.do_action", unavailable)
    with pytest.raises(CacheException) as caught:
        Factory.init_with_config(config())
    assert caught.value.status_code == 503
    assert caught.value._retry_hint.not_before == 220


def test_plugin_uses_unfolded_retry_headers_only_once(wire, monkeypatch):
    from urllib3._collections import HTTPHeaderDict

    from cloud_idaas.core import CacheException

    retry_metadata = pytest.importorskip("cloud_idaas.core.http._retry_hint")
    parse = Mock(wraps=retry_metadata.retry_hint)
    monkeypatch.setattr(retry_metadata, "retry_hint", parse)
    original_headers = HTTPHeaderDict([("Retry-After", "1"), ("Retry-After", "2")])
    response = SimpleNamespace(
        status_code=503,
        headers=dict(original_headers),
        body=io.BytesIO(b"not a JSON response"),
        response=SimpleNamespace(raw=SimpleNamespace(headers=original_headers)),
    )
    monkeypatch.setattr("alibabacloud_tea_openapi.client.DaraCore.do_action", Mock(return_value=response))
    with pytest.raises(CacheException) as caught:
        Factory.init_with_config(config())
    assert caught.value.status_code == 503
    assert not hasattr(caught.value, "_retry_hint")
    parse.assert_called_once_with(503, original_headers, "plugin")
    assert parse.call_args.args[1] is original_headers


@pytest.mark.parametrize("status", [401, 403, 500, 503, None])
def test_plugin_error_keeps_category_status_and_code(wire, monkeypatch, status):
    from Tea.exceptions import TeaException

    from cloud_idaas.core import CacheException, ClientException, ServerException

    error = TeaException(
        {"code": "denied", "message": "role unavailable; access_token=test-value",
         "data": {"statusCode": status, "RequestId": "request", "internal": "private-response"}}
    )
    monkeypatch.setattr(plugin_module, "Client", Mock(side_effect=error))
    expected = CredentialException if status is None else ClientException if status < 500 else ServerException
    with pytest.raises(CacheException) as caught:
        Factory.init_with_config(config())
    assert isinstance(caught.value.cause, expected)
    actual = caught.value.cause
    assert actual.error_code == "denied" and actual.request_id == "request"
    assert actual.error_message == "role unavailable; access_token=<redacted>"
    assert getattr(actual, "status_code", None) == status
    assert actual.cause is None and actual.__cause__ is None and actual.__context__ is None
    # Calling the plugin directly must provide the same protection as the factory boundary.
    monkeypatch.setattr(Factory, "get_client_config", lambda: config())
    with pytest.raises(expected) as direct:
        AlibabaCloudPluginCredentialProvider().get_idaas_credential("api|read")
    assert direct.value.error_message == actual.error_message
    assert direct.value.cause is None and direct.value.__cause__ is None and direct.value.__context__ is None
    assert not wire and not Factory._initialized


@pytest.mark.parametrize(
    "endpoint,expected",
    [
        ("https://eiam.example", "eiam.example"),
        ("http://eiam.example", "eiam.example"),
        ("eiam.example", "eiam.example"),
    ],
)
def test_plugin_endpoint_forms(endpoint, expected):
    assert AlibabaCloudPluginCredentialProvider()._process_openapi_endpoint(endpoint) == expected


@pytest.mark.parametrize("scope", ["", "read", "a|read b|write"])
def test_plugin_invalid_scope_has_configuration_error(scope):
    with pytest.raises(ConfigException):
        AlibabaCloudPluginCredentialProvider()._convert_scope(scope)


def test_plugin_empty_endpoint_is_reported_by_official_configuration(monkeypatch):
    monkeypatch.setattr(Factory, "get_openapi_endpoint", lambda: None)
    assert AlibabaCloudPluginCredentialProvider()._process_openapi_endpoint(None) is None


def test_reset_invalidates_old_provider_before_a_different_identity_is_initialized(wire):
    from cloud_idaas.core import CacheException

    first = config()
    first.client_id = "fake-A"
    Factory.init_with_config(first)
    old = Factory.get_idaas_credential_provider()
    Factory.reset()
    second = config()
    second.client_id = "fake-B"
    Factory.init_with_config(second)
    requests_before = len(wire)
    with pytest.raises(CacheException, match="closed"):
        old.get_credential()
    assert len(wire) == requests_before


def test_plugin_identity_snapshot_does_not_expose_mutable_factory_state(wire):
    Factory.init_with_config(config())
    snapshot = Factory.get_client_config()
    snapshot.client_id = "different"
    snapshot.http_configuration.user_agent_hostname = "different"
    assert Factory.get_client_id() == "client"
    assert Factory.get_http_config().user_agent_hostname is None


@pytest.mark.parametrize(
    ("token_response_extensions", "issued_token_type"),
    [
        ({}, None),
        (
            {"IssuedTokenType": "urn:ietf:params:oauth:token-type:access_token"},
            "urn:ietf:params:oauth:token-type:access_token",
        ),
    ],
)
def test_official_token_model_preserves_optional_issued_token_type(wire, token_response_extensions, issued_token_type):
    Factory.init_with_config(config())
    credential = Factory.get_idaas_credential_provider().get_credential()
    assert credential.token_type == "Bearer"
    assert credential.access_token == "offline-access"
    assert credential.issued_token_type == issued_token_type


@pytest.mark.parametrize(
    ("status", "payload", "exception", "code", "message"),
    [
        (503, b'{"Code":"ServiceUnavailable","Message":"Temporarily unavailable"}', ServerException,
         "ServiceUnavailable", "Temporarily unavailable"),
        (502, b"Gateway diagnostic text", ServerException, "HTTP_502",
         "Upstream returned HTTP 502 without a structured error response"),
        (307, b'{"TokenResponse":{"AccessToken":"offline-access","ExpiresIn":100,"TokenType":"bearer"}}',
         CredentialException, "HTTP_307", "Upstream returned an unexpected redirect (HTTP 307)"),
        (200, b"Gateway diagnostic text", CredentialException, "InvalidCredentialResponse",
         "Upstream returned an invalid response (HTTP 200)"),
        (200, b"42", CredentialException, "InvalidCredentialResponse",
         "Upstream returned an invalid response (HTTP 200)"),
    ],
)
def test_real_plugin_gateway_failure_keeps_request_id_from_headers(
    wire, monkeypatch, status, payload, exception, code, message,
):
    monkeypatch.setattr(Factory, "get_client_config", lambda: config())

    def send(request, runtime):
        return SimpleNamespace(
            status_code=status,
            headers={"x-acs-request-id": "gateway-request"},
            body=io.BytesIO(payload),
        )

    monkeypatch.setattr("alibabacloud_tea_openapi.client.DaraCore.do_action", send)

    with pytest.raises(exception) as caught:
        AlibabaCloudPluginCredentialProvider().get_idaas_credential("api|read")

    error = caught.value
    assert (error.status_code, error.error_code, error.request_id, error.error_message) == (
        status, code, "gateway-request", message,
    )
    assert error.cause is error.__cause__ is error.__context__ is None


def test_vendor_http_debug_is_disabled_for_plugin_requests(signing_credential, monkeypatch):
    monkeypatch.setattr(Factory, "get_client_config", lambda: config())
    response = SimpleNamespace(
        status_code=200,
        reason="OK",
        headers={"Content-Type": "application/json"},
        content=b'{"TokenResponse":{"AccessToken":"offline-access","ExpiresIn":100,"TokenType":"bearer"}}',
    )
    session = Mock()
    session.send.return_value = response
    debug = Mock()
    monkeypatch.setenv("DEBUG", "sdk")
    monkeypatch.setattr(DaraCore, "_get_session", Mock(return_value=session))
    monkeypatch.setattr(DaraCore, "_do_http_debug", debug)

    token = AlibabaCloudPluginCredentialProvider().get_idaas_credential("api|read")

    assert token.token_type == "Bearer"
    session.send.assert_called_once()
    assert session.send.call_args.kwargs.get("allow_redirects") is False
    assert debug.call_count == 0
    assert os.environ["DEBUG"] == "sdk"


def test_credential_chain_suppresses_only_its_tea_wire_debug(wire, signing_credential, caplog):
    def log_wire(label):
        request = SimpleNamespace(method="GET", url=f"https://sts.example/{label}", headers={})
        response = SimpleNamespace(status_code=200, headers={})
        TeaCore._do_http_debug(request, response)

    read_credential = signing_credential.get_credential

    def load_credential():
        log_wire("credential-chain-probe")
        with ThreadPoolExecutor(max_workers=1) as executor:
            executor.submit(log_wire, "other-thread-probe").result(timeout=5)
        return read_credential.return_value

    read_credential.side_effect = load_credential
    with caplog.at_level("DEBUG", logger="alibabacloud-tea"):
        Factory.init_with_config(config())
        log_wire("after-call-probe")

    assert len(wire) == 1
    assert "credential-chain-probe" not in caplog.text
    assert "other-thread-probe" in caplog.text
    assert "after-call-probe" in caplog.text
