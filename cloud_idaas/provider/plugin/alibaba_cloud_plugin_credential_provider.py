from __future__ import annotations

import logging
import re
import time
from collections.abc import Mapping
from contextlib import contextmanager
from copy import copy
from threading import get_ident

from alibabacloud_eiam20211201.models import (
    GenerateOauthTokenRequest,
)

from cloud_idaas.core import (
    ClientException,
    CredentialException,
    IDaaSCredentialProviderFactory,
    IDaaSTokenResponse,
    PluginCredentialProvider,
    ScopeUtil,
    ServerException,
)
from cloud_idaas.core.config import UserAgentConfig
from cloud_idaas.core.http.default_http_client import HttpClientFactory
from cloud_idaas.core.util import sanitize_diagnostic
from cloud_idaas.provider.plugin.audience_scope import AudienceScope

from ._tea_response import _retry_metadata, call_with_error_metadata


@contextmanager
def _without_credential_wire_debug():
    # The default credential chain also uses legacy Tea for STS and metadata.
    logger = logging.getLogger("alibabacloud-tea")
    thread = get_ident()

    def keep_record(record):
        return get_ident() != thread or record.levelno > logging.DEBUG

    logger.addFilter(keep_record)
    try:
        yield
    finally:
        logger.removeFilter(keep_record)


def _credential_client():
    from alibabacloud_credentials.client import Client

    return Client()


def _normalized_headers(headers):
    if not isinstance(headers, Mapping):
        return headers
    keys = [key for key in headers if isinstance(key, str) and key.lower() == "user-agent"]
    if not keys:
        return headers
    logger = logging.getLogger(__name__)
    if len(keys) > 1:
        logger.warning("Multiple User-Agent headers provided; normalizing to a single User-Agent header")
    result = {key: value for key, value in headers.items() if key not in keys}
    for key in keys:
        normalized = UserAgentConfig.normalize_user_agent_override(headers[key])
        if normalized is None:
            logger.warning("Ignoring invalid explicit User-Agent header")
        else:
            result["user-agent"] = normalized
    return result


def _openapi_client(config):
    from alibabacloud_eiam20211201.client import Client

    class TokenApiClient(Client):
        def get_rpc_headers(self) -> dict[str, str] | None:
            """Normalize the final per-request override before Tea signs it."""
            return _normalized_headers(super().get_rpc_headers())

        def do_request(self, params, request, runtime):
            request = copy(request)
            request.headers = _normalized_headers(request.headers)
            if runtime.extends_parameters is not None:
                runtime = copy(runtime)
                runtime.extends_parameters = copy(runtime.extends_parameters)
                runtime.extends_parameters.headers = _normalized_headers(runtime.extends_parameters.headers)
            return call_with_error_metadata(
                super().do_request,
                params,
                request,
                runtime,
                https_proxy=config.https_proxy,
            )

    return TokenApiClient(config)


CredentialClient = _credential_client
Client = _openapi_client


def _identifier(value):
    if not isinstance(value, str) or sanitize_diagnostic(value) != value:
        return None
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", value):
        return value
    return None


def _status_code(error, response):
    data = getattr(error, "data", None)
    data = data if isinstance(data, Mapping) else {}
    for value in (
        getattr(error, "status_code", None),
        getattr(error, "statusCode", None),
        data.get("statusCode"),
        getattr(response, "status_code", None),
    ):
        if isinstance(value, str) and re.fullmatch(r"[1-5][0-9]{2}", value):
            return int(value)
        if type(value) is int and 100 <= value <= 599:
            return value
    return None


def _request_id(data, headers):
    headers = {key.lower(): value for key, value in headers.items()} if isinstance(headers, Mapping) else {}
    for value in (
        data.get("request_id"),
        data.get("RequestId"),
        data.get("requestId"),
        data.get("requestid"),
        data.get("RequestID"),
        headers.get("x-idaas-request-id"),
        headers.get("x-acs-request-id"),
        headers.get("x-acs-requestid"),
        headers.get("x-request-id"),
        headers.get("x-ca-request-id"),
        headers.get("request-id"),
    ):
        if value != "None" and (safe := _identifier(value)) is not None:
            return safe
    return None


def _public_error(error: Exception, response=None) -> ClientException | ServerException | CredentialException:
    original = error
    inner = getattr(error, "inner_exception", None)
    if isinstance(inner, Exception):
        error = inner
    data = getattr(error, "data", None)
    data = data if isinstance(data, Mapping) else {}
    status = _status_code(error, response)
    raw_code = (
        data.get("error")
        or data.get("error_code")
        or data.get("Code")
        or data.get("code")
        or getattr(error, "error_code", None)
        or getattr(error, "code", None)
    )
    code = _identifier(str(raw_code) if type(raw_code) is int else raw_code)
    if code == "None" or (code and not re.fullmatch(r"(?:[A-Za-z][A-Za-z0-9._:-]{0,127}|[3-5][0-9]{2})", code)):
        code = None
    trace_id = (
        _request_id(data, getattr(error, "headers", None))
        or _request_id(
            {name: getattr(error, name, None) for name in ("RequestId", "requestId", "request_id")},
            getattr(response, "headers", None),
        )
        or _request_id({"request_id": getattr(getattr(response, "body", None), "request_id", None)}, None)
    )
    # Tea's string representation includes the entire response.
    detail = (
        data.get("Message")
        or data.get("message")
        or data.get("error_description")
        or getattr(error, "error_message", None)
        or getattr(error, "message", None)
    )
    message = sanitize_diagnostic(detail)
    message = message.strip()[:1024] if message else "Alibaba Cloud token request failed"
    if status is not None and 400 <= status < 600:
        category = ClientException if status < 500 else ServerException
        failure = category(code or f"HTTP_{status}", message, trace_id, status_code=status)
    else:
        failure = CredentialException(code or "PluginRequestFailed", message, request_id=trace_id)
        failure.status_code = status
    if _retry_metadata is not None:
        _retry_metadata.copy_retry_metadata(original, failure)
        _retry_metadata.copy_retry_metadata(error, failure)
        sampled = any(getattr(source, "_retry_hint_sampled", False) is True for source in (original, error))
        if not sampled and getattr(failure, "_retry_hint", None) is None:
            headers = getattr(error, "headers", None) or getattr(response, "headers", None)
            _retry_metadata.attach_retry_hint(
                failure, _retry_metadata.retry_hint(status, headers, "plugin", allow_any_status=True)
            )
    return failure


class AlibabaCloudPluginCredentialProvider(PluginCredentialProvider):
    def get_idaas_credential(self, scope: str) -> IDaaSTokenResponse:
        started = time.time()
        audience_scope = self._convert_scope(scope)
        identity = IDaaSCredentialProviderFactory.get_client_config()

        response = None
        try:
            from alibabacloud_tea_openapi.models import Config, GlobalParameters

            config = Config()
            config.endpoint = self._process_openapi_endpoint(identity.openapi_endpoint)
            http_config = identity.http_configuration
            component = UserAgentConfig.component(
                "idaas-python-core-alibabacloud-authentication-plugin",
                "cloud-idaas-core-alibabacloud-authentication-plugin",
            )
            user_agent = UserAgentConfig.get_user_agent_message(http_config, primary_component=component)
            config.user_agent = user_agent  # Prevent Tea from consulting ALIBABA_CLOUD_USER_AGENT.
            config.global_parameters = GlobalParameters(headers={"user-agent": user_agent})
            config.connect_timeout = http_config.connect_timeout
            config.read_timeout = http_config.read_timeout
            # An explicit false forces direct EIAM connections. An omitted
            # flag lets the plugin inherit the resolved Core proxy settings.
            if http_config.use_https_proxy is not False:
                proxy_config = HttpClientFactory.get_proxy_configuration()
                if proxy_config is not None and proxy_config.use_https_proxy:
                    config.https_proxy = proxy_config.https_proxy
            request = GenerateOauthTokenRequest()
            request.instance_id = identity.idaas_instance_id
            request.application_id = identity.client_id
            request.audience = audience_scope.audience
            request.scope_values = audience_scope.scope_values

            with _without_credential_wire_debug():
                config.credential = CredentialClient()
                client = Client(config)
                response = client.generate_oauth_token(request)
            body = response.body
            token_response = getattr(body, "token_response", None)
            if token_response is None:
                raise CredentialException("InvalidCredentialResponse", "Alibaba Cloud returned no token response")
            return self._convert_idaas_token_response(token_response).validate(started)
        except Exception as error:
            failure = _public_error(error, response)
        raise failure

    def _process_openapi_endpoint(self, open_api_endpoint: str | None) -> str | None:
        """Strip any HTTP scheme before passing the host to the HTTPS client."""
        real_endpoint = open_api_endpoint

        if not real_endpoint or not real_endpoint.strip():
            return real_endpoint

        if real_endpoint.startswith("https://"):
            real_endpoint = real_endpoint[8:]
        elif real_endpoint.startswith("http://"):
            real_endpoint = real_endpoint[7:]

        return real_endpoint

    def _convert_scope(self, scopes: str) -> AudienceScope:
        ScopeUtil.validate_scope(scopes)
        scope_list = ScopeUtil.split_scope(scopes)
        audience_scope = AudienceScope()
        audience_scope.audience = scope_list[0].split("|", 1)[0]
        audience_scope.scope_values = sorted({scope.split("|", 1)[1] for scope in scope_list})
        return audience_scope

    def _convert_idaas_token_response(self, token_response) -> IDaaSTokenResponse:
        idaas_token_response = IDaaSTokenResponse()
        idaas_token_response.access_token = token_response.access_token
        idaas_token_response.expires_in = token_response.expires_in
        idaas_token_response.expires_at = token_response.expires_at
        idaas_token_response.token_type = token_response.token_type
        idaas_token_response.issued_token_type = token_response.issued_token_type
        idaas_token_response.scope = getattr(token_response, "scope", None)
        return idaas_token_response
