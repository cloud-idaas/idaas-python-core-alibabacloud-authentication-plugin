import importlib.metadata
import logging
import sys
import time
import traceback
from unittest.mock import Mock

import pytest
from alibabacloud_eiam20211201.models import (
    GenerateOauthTokenResponse,
    GenerateOauthTokenResponseBody,
    GenerateOauthTokenResponseBodyTokenResponse,
)
from darabonba.exceptions import DaraException
from Tea.exceptions import TeaException

from cloud_idaas.core import (
    CacheException,
    ClientException,
    ConfigException,
    CredentialException,
    IDaaSClientConfig,
    IDaaSCredentialProviderFactory,
    ServerException,
)
from cloud_idaas.core.util.plugin_credential_provider_util import PluginCredentialProviderUtil
from cloud_idaas.provider.plugin import AlibabaCloudPluginCredentialProvider
from cloud_idaas.provider.plugin import alibaba_cloud_plugin_credential_provider as plugin_module

SCOPE = "api.example.com|read:file"
SECRET = "synthetic-access-token-do-not-log"
PLUGIN_NAME = "alibabacloudPluginCredentialProvider"


def official_response(**overrides):
    values = {
        "access_token": SECRET,
        "expires_at": int(time.time()) + 3600,
        "expires_in": 3600,
        "token_type": "Bearer",
        "issued_token_type": "urn:ietf:params:oauth:token-type:access_token",
    }
    values.update(overrides)
    token = GenerateOauthTokenResponseBodyTokenResponse(**values)
    return GenerateOauthTokenResponse(body=GenerateOauthTokenResponseBody(token_response=token))


@pytest.fixture
def sdk(monkeypatch):
    credential = Mock()
    client = Mock()
    client.generate_oauth_token.return_value = official_response()
    monkeypatch.setattr(plugin_module, "CredentialClient", Mock(return_value=credential))
    monkeypatch.setattr(plugin_module, "Client", Mock(return_value=client))
    monkeypatch.setattr(IDaaSCredentialProviderFactory, "get_openapi_endpoint", lambda: "https://eiam.example.com")
    monkeypatch.setattr(IDaaSCredentialProviderFactory, "get_idaas_instance_id", lambda: "idaas_synthetic")
    monkeypatch.setattr(IDaaSCredentialProviderFactory, "get_client_id", lambda: "app_synthetic")
    identity = IDaaSClientConfig.from_dict(
        {
            "idaasInstanceId": "idaas_synthetic",
            "clientId": "app_synthetic",
            "scope": SCOPE,
            "openApiEndpoint": "https://eiam.example.com",
            "authnConfiguration": {"authnMethod": "PLUGIN", "pluginName": PLUGIN_NAME},
        }
    )
    monkeypatch.setattr(IDaaSCredentialProviderFactory, "get_client_config", lambda: identity)
    return client


def test_official_model_and_request(sdk):
    result = AlibabaCloudPluginCredentialProvider().get_idaas_credential(SCOPE)
    assert result.access_token == SECRET
    assert result.token_type == "Bearer"
    assert result.issued_token_type == "urn:ietf:params:oauth:token-type:access_token"
    request = sdk.generate_oauth_token.call_args.args[0]
    assert request.instance_id == "idaas_synthetic"
    assert request.application_id == "app_synthetic"
    assert request.audience == "api.example.com"
    assert request.scope_values == ["read:file"]
    config = plugin_module.Client.call_args.args[0]
    assert config.endpoint == "eiam.example.com"
    assert config.credential is plugin_module.CredentialClient.return_value


@pytest.mark.parametrize("token_type", [None, "", "MAC", 7, False])
def test_explicit_invalid_type_is_preserved(sdk, token_type):
    sdk.generate_oauth_token.return_value = official_response(token_type=token_type)
    provider = AlibabaCloudPluginCredentialProvider()
    result = provider._convert_idaas_token_response(sdk.generate_oauth_token.return_value.body.token_response)
    assert result.token_type is token_type
    with pytest.raises(CredentialException):
        provider.get_idaas_credential(SCOPE)


@pytest.mark.parametrize("issued_type", [None, "", "invalid", 7])
def test_issued_type_is_preserved(sdk, issued_type):
    sdk.generate_oauth_token.return_value = official_response(issued_token_type=issued_type)
    assert AlibabaCloudPluginCredentialProvider().get_idaas_credential(SCOPE).issued_token_type is issued_type


def assert_safe(error, caplog):
    assert error.__context__ is None
    assert error.__cause__ is None
    assert error.cause is None
    assert SECRET not in str(error)
    assert SECRET not in repr(vars(error))
    assert SECRET not in "".join(traceback.format_exception(type(error), error, error.__traceback__))
    assert SECRET not in caplog.text
    assert all(record.exc_info is None for record in caplog.records)


@pytest.mark.parametrize("exception_class", [TeaException, DaraException])
@pytest.mark.parametrize(
    "status, expected",
    [
        (400, ClientException),
        (403, ClientException),
        (499, ClientException),
        (500, ServerException),
        (599, ServerException),
        (None, CredentialException),
        (200, CredentialException),
        (600, CredentialException),
        (False, CredentialException),
        ("secret", CredentialException),
    ],
)
@pytest.mark.parametrize("location", ["statusCode", "status_code", "data"])
def test_real_sdk_error_mapping(sdk, caplog, exception_class, status, expected, location):
    error = exception_class(
        {
            "code": "access_token=" + SECRET,
            "message": "api_key=" + SECRET,
            "data": {"RequestId": "request=" + SECRET, "statusCode": status},
        }
    )
    if location != "statusCode":
        if hasattr(error, "statusCode"):
            del error.statusCode
        if location == "status_code":
            error.status_code = status
            error.data = {"RequestId": "request=" + SECRET}
    sdk.generate_oauth_token.side_effect = error
    with caplog.at_level(logging.ERROR), pytest.raises(expected) as caught:
        AlibabaCloudPluginCredentialProvider().get_idaas_credential(SCOPE)
    assert_safe(caught.value, caplog)
    if isinstance(caught.value, (ClientException, ServerException)):
        assert caught.value.request_id is None


@pytest.mark.parametrize("exception_class", [TeaException, DaraException])
@pytest.mark.parametrize("status, expected", [(403, ClientException), (503, ServerException)])
@pytest.mark.parametrize("name", ["RequestId", "requestId", "request_id"])
@pytest.mark.parametrize("location", ["data", "attribute"])
@pytest.mark.parametrize(
    "request_id",
    [
        "req_synthetic-123",
        "req-synthetic-123",
        "5D1A6B7C-1234-5678-90AB-CDEF01234567",
        "5D1A6B7C1234567890ABCDEF01234567",
    ],
)
def test_safe_request_id_is_retained(sdk, caplog, exception_class, status, expected, name, location, request_id):
    error = exception_class(
        {"code": "access_token=" + SECRET, "message": "api_key=" + SECRET, "data": {"statusCode": status}}
    )
    if location == "data":
        error.data[name] = request_id
    else:
        setattr(error, name, request_id)
    sdk.generate_oauth_token.side_effect = error
    with pytest.raises(expected) as caught:
        AlibabaCloudPluginCredentialProvider().get_idaas_credential(SCOPE)
    assert caught.value.request_id == request_id
    assert_safe(caught.value, caplog)


@pytest.mark.parametrize("exception_class", [TeaException, DaraException])
@pytest.mark.parametrize(
    "request_id",
    [
        None,
        "",
        "a" * 129,
        "access_token=" + SECRET,
        "req_" + "a" * 125,
        "request=" + SECRET,
        "id\n" + SECRET,
        "id\r" + SECRET,
        "id " + SECRET,
        "请求编号",
        7,
        {"id": SECRET},
    ],
)
def test_unsafe_request_id_is_rejected(sdk, caplog, exception_class, request_id):
    error = exception_class(
        {"code": "access_token=" + SECRET, "message": "api_key=" + SECRET, "data": {"statusCode": 403}}
    )
    for name in ("RequestId", "requestId", "request_id"):
        error.data[name] = request_id
        setattr(error, name, request_id)
    sdk.generate_oauth_token.side_effect = error
    with pytest.raises(ClientException) as caught:
        AlibabaCloudPluginCredentialProvider().get_idaas_credential(SCOPE)
    assert caught.value.request_id is None
    assert_safe(caught.value, caplog)


@pytest.mark.parametrize("stage", ["credentials", "client", "call", "response"])
def test_failures_sanitized_at_every_stage(sdk, monkeypatch, caplog, stage):
    failure = RuntimeError(SECRET)
    if stage == "credentials":
        monkeypatch.setattr(plugin_module, "CredentialClient", Mock(side_effect=failure))
    elif stage == "client":
        monkeypatch.setattr(plugin_module, "Client", Mock(side_effect=failure))
    elif stage == "call":
        sdk.generate_oauth_token.side_effect = failure
    else:
        sdk.generate_oauth_token.return_value = GenerateOauthTokenResponse()
    with pytest.raises(CredentialException) as caught:
        AlibabaCloudPluginCredentialProvider().get_idaas_credential(SCOPE)
    assert_safe(caught.value, caplog)


def test_string_status_code(sdk):
    sdk.generate_oauth_token.side_effect = DaraException({"data": {"statusCode": "429"}})
    with pytest.raises(ClientException):
        AlibabaCloudPluginCredentialProvider().get_idaas_credential(SCOPE)


@pytest.mark.parametrize("scope", [None, "", " ", SECRET, "a|one b|two", "a|b|c"])
def test_invalid_scope_does_not_construct_credentials(sdk, scope):
    with pytest.raises(ConfigException) as caught:
        AlibabaCloudPluginCredentialProvider().get_idaas_credential(scope)
    assert SECRET not in str(caught.value)
    plugin_module.CredentialClient.assert_not_called()


@pytest.mark.parametrize(
    "endpoint, expected",
    [
        (None, None),
        ("", ""),
        ("https://eiam.test", "eiam.test"),
        ("http://eiam.test", "eiam.test"),
        ("eiam.test", "eiam.test"),
        (" ", " "),
    ],
)
def test_endpoint_compatibility(sdk, endpoint, expected):
    assert AlibabaCloudPluginCredentialProvider()._process_openapi_endpoint(endpoint) == expected


def test_empty_factory_endpoint(sdk, monkeypatch):
    monkeypatch.setattr(IDaaSCredentialProviderFactory, "get_openapi_endpoint", lambda: None)
    assert AlibabaCloudPluginCredentialProvider()._process_openapi_endpoint(None) is None


def test_scope_deduplication(sdk):
    converted = AlibabaCloudPluginCredentialProvider()._convert_scope("a|write a|read a|read")
    assert converted.audience == "a"
    assert set(converted.scope_values) == {"write", "read"}


@pytest.fixture
def configured_factory():
    IDaaSCredentialProviderFactory.reset()
    PluginCredentialProviderUtil._plugin_credential_provider_dict = None
    config = IDaaSClientConfig.from_dict(
        {
            "idaasInstanceId": "idaas_synthetic",
            "clientId": "app_synthetic",
            "scope": SCOPE,
            "issuer": "https://example.com/oauth2",
            "tokenEndpoint": "https://example.com/oauth2/token",
            "openApiEndpoint": "eiam.example.com",
            "authnConfiguration": {"identityType": "CLIENT", "authnMethod": "PLUGIN", "pluginName": PLUGIN_NAME},
        }
    )
    IDaaSCredentialProviderFactory.init_with_config(config)
    yield
    IDaaSCredentialProviderFactory.reset()
    PluginCredentialProviderUtil._plugin_credential_provider_dict = None


def test_actual_entrypoint_and_documented_core_factory(sdk, configured_factory):
    if sys.version_info >= (3, 10):
        eps = importlib.metadata.entry_points(group="cloud_idaas.core.plugins")
    else:
        eps = importlib.metadata.entry_points().get("cloud_idaas.core.plugins", [])
    entry = next(ep for ep in eps if ep.name == PLUGIN_NAME)
    assert entry.load() is AlibabaCloudPluginCredentialProvider
    provider = IDaaSCredentialProviderFactory.get_idaas_credential_provider()
    assert provider.get_bearer_token() == SECRET
    assert provider.get_credential().issued_token_type == "urn:ietf:params:oauth:token-type:access_token"
    assert sdk.generate_oauth_token.call_count == 1


@pytest.mark.parametrize(
    "overrides",
    [
        {"token_type": "MAC"},
        {"token_type": ""},
        {"token_type": None},
        {"expires_in": 0},
        {"expires_at": int(time.time()) - 1},
    ],
)
def test_core_rejects_invalid_official_response(sdk, configured_factory, overrides):
    sdk.generate_oauth_token.return_value = official_response(**overrides)
    IDaaSCredentialProviderFactory.get_idaas_credential_provider().get_cached_result_supplier()._cached_value = None
    with pytest.raises(CacheException) as caught:
        IDaaSCredentialProviderFactory.get_idaas_credential_provider().get_bearer_token()
    assert isinstance(caught.value.cause, CredentialException)


@pytest.mark.parametrize("request_id", ["request", "gateway-request", "req_", "12345678-1234-1234-1234-not-hex-value"])
def test_printable_bounded_service_request_ids_follow_main_contract(sdk, request_id):
    error = TeaException(
        {
            "code": "ServiceUnavailable",
            "message": "Service unavailable",
            "data": {"statusCode": 503, "RequestId": request_id},
        }
    )
    sdk.generate_oauth_token.side_effect = error
    with pytest.raises(ServerException) as caught:
        AlibabaCloudPluginCredentialProvider().get_idaas_credential(SCOPE)
    assert caught.value.request_id == request_id
    assert caught.value.error_code == "ServiceUnavailable"
    assert caught.value.error_message == "Service unavailable"
