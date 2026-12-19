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
        (
            {"useHttpsProxy": True, "httpsProxy": "http://explicit.invalid:8888"},
            None,
            None,
            {"https": "http://explicit.invalid:8888"},
        ),
        (
            {"useHttpsProxy": True, "httpsProxy": "http://explicit.invalid:8888"},
            "true",
            "http://env.invalid:8888",
            {"https": "http://explicit.invalid:8888"},
        ),
        ({"useHttpsProxy": False}, "true", "http://env.invalid:8888", {}),
        ({"useHttpsProxy": False, "httpsProxy": "http://explicit.invalid:8888"}, "true", "http://env.invalid:8888", {}),
        ({}, None, "http://env.invalid:8888", {}),
        ({}, "true", "http://env.invalid:8888", {"https": "http://env.invalid:8888"}),
    ],
)
def test_eiam_proxy_route_survives_factory_warmup_and_refresh(
    vendor_session,
    monkeypatch,
    http,
    use_env,
    environment_proxy,
    expected_proxies,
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
        (
            requests_errors.ProxyError(
                urllib3_errors.MaxRetryError(
                    None, "/", urllib3_errors.ProxyError("offline-diagnostic", urllib3_errors.ConnectTimeoutError())
                )
            ),
            "ProxyConnectError",
        ),
        (
            requests_errors.ConnectionError(
                urllib3_errors.MaxRetryError(
                    None, "/", urllib3_errors.NameResolutionError("offline.invalid", None, socket.gaierror())
                )
            ),
            "DnsResolutionError",
        ),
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
        Factory.init_with_config(config(), sleeper=lambda _: None)
    monkeypatch.setattr(Factory, "get_client_config", lambda: config())
    with pytest.raises(CredentialException) as direct:
        AlibabaCloudPluginCredentialProvider().get_idaas_credential("api|read")

    # One direct call plus one or four attempts during factory warmup.
    expected = 2 if code in ("TlsError", "ProxyError", "PluginRequestFailed") else 5
    assert vendor_session.send.call_count == expected
    for failure in (wrapped.value.cause, direct.value):
        assert isinstance(failure, CredentialException)
        assert failure.error_code == code
        assert failure.status_code is None and failure.request_id is None
        assert failure.cause is failure.__cause__ is failure.__context__ is None
        assert "offline-diagnostic" not in str(failure)
    assert "offline-diagnostic" not in caplog.text


def test_real_plugin_request_strips_official_ua_and_puts_plugin_first(wire):
    Factory.init_with_config(config(userAgentHostname="worker", userAgentApplicationName="app"))
    request, runtime = wire[0]
    headers = {key.lower(): value for key, value in request.headers.items()}
    value = headers["user-agent"]
    plugin_component = "/".join(
        UserAgentConfig.component(
            "idaas-python-core-alibabacloud-authentication-plugin",
            "cloud-idaas-core-alibabacloud-authentication-plugin",
        )
    )
    core_component = "/".join(UserAgentConfig.component("idaas-python-core-sdk", "cloud-idaas-core"))
    assert "AlibabaCloud" not in value
    assert "TeaDSL" not in value
    assert not plugin_component.endswith("unknown")
    assert not core_component.endswith("unknown")
    assert value.startswith(f"{plugin_component} {core_component} Python/")
    assert "OS(" in value
    assert value.count(plugin_component) == 1
    assert value.count(core_component) == 1
    assert "hostname/worker" in value and "app/app" in value
    assert sum(key.lower() == "user-agent" for key in request.headers) == 1
    assert runtime["connectTimeout"] == 5000 and runtime["readTimeout"] == 10000
    assert Factory.get_idaas_credential_provider().get_credential().token_type == "Bearer"
    assert len(wire) == 1


def test_plugin_hostname_disable_and_existing_custom_ua_semantics(wire):
    Factory.init_with_config(config(userAgentHostnameEnabled=False, userAgentHostname="ignored", userAgent="custom/2"))
    value = wire[0][0].headers["user-agent"]
    assert value == "custom/2"
    assert "AlibabaCloud" not in value
    assert "TeaDSL" not in value
    assert "hostname/" not in value


def test_plugin_missing_or_invalid_token_type_is_not_repaired():
    source = SimpleNamespace(
        access_token="token", expires_in=100, expires_at=None, token_type=None, issued_token_type=None
    )
    result = AlibabaCloudPluginCredentialProvider()._convert_idaas_token_response(source)
    import time

    with pytest.raises(CredentialException):
        result.validate(time.time())


def test_plugin_invalid_source_header_is_sanitized_without_blocking(wire):
    Factory.init_with_config(config(userAgentHostname="bad\r\nX-Injected: value"))
    assert len(wire) == 1
    value = wire[0][0].headers["user-agent"]
    assert value.startswith("idaas-python-core-alibabacloud-authentication-plugin/")
    assert "hostname/badX-Injected-value" in value
    assert "\r" not in value and "\n" not in value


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
        Factory.init_with_config(config(), sleeper=lambda _: None)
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
        Factory.init_with_config(config(), sleeper=lambda _: None)
    assert caught.value.status_code == 503
    assert not hasattr(caught.value, "_retry_hint")
    assert parse.call_count == 4
    for call in parse.call_args_list:
        assert call.args == (503, original_headers, "plugin")
        assert call.args[1] is original_headers


@pytest.mark.parametrize("status", [401, 403, 500, 503, None])
def test_plugin_error_keeps_category_status_and_code(wire, monkeypatch, status):
    from Tea.exceptions import TeaException

    from cloud_idaas.core import CacheException, ClientException, ServerException

    error = TeaException(
        {
            "code": "denied",
            "message": "role unavailable; access_token=test-value",
            "data": {"statusCode": status, "RequestId": "request", "internal": "private-response"},
        }
    )
    monkeypatch.setattr(plugin_module, "Client", Mock(side_effect=error))
    expected = CredentialException if status is None else ClientException if status < 500 else ServerException
    with pytest.raises(CacheException) as caught:
        Factory.init_with_config(config(), sleeper=lambda _: None)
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
    Factory.init_with_config(config(), sleeper=lambda _: None)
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
    Factory.init_with_config(config(), sleeper=lambda _: None)
    credential = Factory.get_idaas_credential_provider().get_credential()
    assert credential.token_type == "Bearer"
    assert credential.access_token == "offline-access"
    assert credential.issued_token_type == issued_token_type


@pytest.mark.parametrize(
    ("status", "payload", "exception", "code", "message"),
    [
        (
            503,
            b'{"Code":"ServiceUnavailable","Message":"Temporarily unavailable"}',
            ServerException,
            "ServiceUnavailable",
            "Temporarily unavailable",
        ),
        (
            502,
            b"Gateway diagnostic text",
            ServerException,
            "HTTP_502",
            "Upstream returned HTTP 502 without a structured error response",
        ),
        (
            307,
            b'{"TokenResponse":{"AccessToken":"offline-access","ExpiresIn":100,"TokenType":"bearer"}}',
            CredentialException,
            "HTTP_307",
            "Upstream returned an unexpected redirect (HTTP 307)",
        ),
        (
            200,
            b"Gateway diagnostic text",
            CredentialException,
            "InvalidCredentialResponse",
            "Upstream returned an invalid response (HTTP 200)",
        ),
        (
            200,
            b"42",
            CredentialException,
            "InvalidCredentialResponse",
            "Upstream returned an invalid response (HTTP 200)",
        ),
    ],
)
def test_real_plugin_gateway_failure_keeps_request_id_from_headers(
    wire,
    monkeypatch,
    status,
    payload,
    exception,
    code,
    message,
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
        status,
        code,
        "gateway-request",
        message,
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
        Factory.init_with_config(config(), sleeper=lambda _: None)
        log_wire("after-call-probe")

    assert len(wire) == 1
    assert "credential-chain-probe" not in caplog.text
    assert "other-thread-probe" in caplog.text
    assert "after-call-probe" in caplog.text


def test_plugin_gateway_throttling_retries_only_in_factory(wire, monkeypatch, caplog):
    responses = [
        (400, {"Code": "Throttling.Api", "Message": "private diagnostic"}),
        (400, {"error_code": "Throttling.User"}),
        (200, {"TokenResponse": {"AccessToken": "recovered", "ExpiresIn": 100, "TokenType": "bearer"}}),
    ]

    def send(request, runtime):
        status, body = responses.pop(0)
        return SimpleNamespace(
            status_code=status, headers={"X-IDaaS-Request-Id": "reqpre_gateway"},
            body=io.BytesIO(json.dumps(body).encode()),
        )

    monkeypatch.setattr("alibabacloud_tea_openapi.client.DaraCore.do_action", send)
    sleeps = []
    Factory.init_with_config(config(), sleeper=sleeps.append, random_source=lambda: 0.0)
    assert Factory.get_idaas_credential_provider().get_bearer_token() == "recovered"
    assert sleeps == [0.25, 0.5] and not responses
    assert "errorCode=Throttling.Api requestId=reqpre_gateway" in caplog.text
    assert "errorCode=Throttling.User requestId=reqpre_gateway" in caplog.text
    assert "private diagnostic" not in caplog.text


def test_plugin_pop_401(wire, monkeypatch):
    from cloud_idaas.core import ClientException

    response = SimpleNamespace(status_code=200, headers={"X-Ca-Request-Id": "reqdaily_401"},
                               body=io.BytesIO(b'{"code":"401"}'))
    send = Mock(return_value=response)
    monkeypatch.setattr("alibabacloud_tea_openapi.client.DaraCore.do_action", send)
    with pytest.raises(CacheException) as err:
        Factory.init_with_config(config(), sleeper=lambda _: None)
    assert isinstance(err.value.cause, ClientException)
    assert (err.value.status_code, err.value.request_id) == (401, "reqdaily_401")
    send.assert_called_once()


def test_plugin_transient_retry_hint_and_safe_summary(wire, monkeypatch, caplog):
    response = SimpleNamespace(
        status_code=403, headers={"Retry-After": "6"},
        body=io.BytesIO(b'{"Code":"primary_instance_in_transition","Message":"INTERNAL_SENTINEL"}'),
    )
    send = Mock(return_value=response)
    monkeypatch.setattr("alibabacloud_tea_openapi.client.DaraCore.do_action", send)
    sleep = Mock()
    with pytest.raises(CacheException) as err:
        Factory.init_with_config(config(), sleeper=sleep)
    send.assert_called_once()
    sleep.assert_not_called()
    assert err.value.cause.error_message == "INTERNAL_SENTINEL"
    assert err.value.cause.retry_after == 6
    assert "INTERNAL_SENTINEL" not in f"{err.value} {err.value.cause!r} {caplog.text}"


def _agents(headers):
    return [value for key, value in headers.items() if key.lower() == "user-agent"]


@pytest.mark.parametrize(
    "configured, explicit, expected",
    [
        ("c" * 512, {}, "c" * 512),
        ("c" * 513, {}, None),
        ("bad\r\nconfig", {}, None),
        ("configured", {"USER-AGENT": "x" * 512}, "x" * 512),
        ("configured", {"User-Agent": "x" * 513}, "configured"),
        ("configured", {"User-Agent": "bad\r\nvalue"}, "configured"),
        ("configured", {"User-Agent": "non-ASCII: 中文"}, "configured"),
        ("configured", {"User-Agent": "first", "user-agent": "last", "USER-AGENT": "bad\t"}, "last"),
    ],
)
def test_plugin_signed_user_agent_reaches_prepared_request(vendor_session, monkeypatch, configured, explicit, expected):
    from alibabacloud_tea_openapi.utils import Utils

    monkeypatch.setenv("ALIBABA_CLOUD_USER_AGENT", "environment-probe")
    selected = []
    sign = Utils.get_authorization

    def capture(request, *args):
        signature = sign(request, *args)
        selected.append((_agents(request.headers), signature))
        return signature

    def make_client(settings):
        client = plugin_module._openapi_client(settings)
        client.set_rpc_headers(explicit.copy())
        return client

    monkeypatch.setattr(Utils, "get_authorization", capture)
    monkeypatch.setattr(plugin_module, "Client", make_client)
    Factory.init_with_config(config(userAgent=configured))
    sent = vendor_session.send.call_args.args[0].headers
    assert selected == [(_agents(sent), sent["Authorization"])] and len(selected[0][0]) == 1
    assert sent["Authorization"].startswith("ACS3-HMAC-SHA256 Credential=offline-id,")
    actual = sent["User-Agent"]
    if expected is None:
        assert actual.startswith("idaas-python-core-alibabacloud-authentication-plugin/")
    else:
        assert actual == expected
    assert len(actual.encode("ascii")) <= 512 and actual.isprintable()
    assert "environment-probe" not in actual and "offline-secret" not in actual and "offline-id" not in actual


def test_plugin_interleaved_tea_instances_preserve_headers_and_signatures(vendor_session, monkeypatch):
    from alibabacloud_tea_openapi.client import Client
    from alibabacloud_tea_openapi.models import Config, GlobalParameters, OpenApiRequest, Params
    from alibabacloud_tea_openapi.utils import Utils
    from darabonba.runtime import ExtendsParameters, RuntimeOptions

    def settings(name):
        return Config(
            endpoint="eiam.example",
            access_key_id=name,
            access_key_secret="offline-secret",
            user_agent=name + "/1",
            global_parameters=GlobalParameters(headers={"user-agent": name + "/1"}),
        )

    first = plugin_module._openapi_client(settings("first"))
    second = plugin_module._openapi_client(settings("second"))
    ordinary = Client(Config(endpoint="ordinary.example", access_key_id="ordinary", access_key_secret="test-secret",
                             user_agent="ordinary/1"))
    params = Params(
        action="GenerateOauthToken", version="2021-12-01", protocol="HTTPS", method="POST",
        auth_type="AK", style="RPC", pathname="/", body_type="json", req_body_type="formData",
    )
    sign = Utils.get_authorization
    request = OpenApiRequest(headers={"User-Agent": "first-request/1", "user-agent": "bad\r\n"})
    runtime = RuntimeOptions(extends_parameters=ExtendsParameters(headers={"User-Agent": "extended/1"}))

    def interleave(outgoing, algorithm, payload, key, secret):
        if key == "first":
            second.do_request(params, OpenApiRequest(), runtime)
            ordinary.do_request(params, OpenApiRequest(), RuntimeOptions())
        return sign(outgoing, algorithm, payload, key, secret)

    monkeypatch.setattr(Utils, "get_authorization", interleave)
    first.do_request(params, request, runtime)
    second_headers, plain_headers, first_headers = [call.args[0].headers for call in vendor_session.send.call_args_list]
    assert _agents(first_headers) == ["first-request/1"]
    assert _agents(second_headers) == ["extended/1"]
    assert "ordinary/1" in plain_headers["User-Agent"] and "AlibabaCloud" in plain_headers["User-Agent"]
    for name, headers in (("first", first_headers), ("second", second_headers), ("ordinary", plain_headers)):
        assert "Credential=" + name + "," in headers["Authorization"]
    assert request.headers == {"User-Agent": "first-request/1", "user-agent": "bad\r\n"}
    assert runtime.extends_parameters.headers == {"User-Agent": "extended/1"}
    assert first._global_parameters.headers == {"user-agent": "first/1"}
    assert second._global_parameters.headers == {"user-agent": "second/1"}
