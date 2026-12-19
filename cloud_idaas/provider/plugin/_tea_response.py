"""Preserve HTTP error metadata before the Tea client parses the response."""

from collections.abc import Mapping
from types import FunctionType

from requests import exceptions as requests_errors
from urllib3 import exceptions as urllib3_errors
from urllib3.util import parse_url

from cloud_idaas.core import CredentialException
from cloud_idaas.core.constants import ErrorCode

try:
    import cloud_idaas.core.http._retry_hint as _retry_metadata
except ModuleNotFoundError as error:
    if error.name != "cloud_idaas.core.http._retry_hint":
        raise
    _retry_metadata = None



class _ResponseError(CredentialException):
    def __init__(self, status, headers, error=None):
        self.status_code = status
        self.headers = headers
        source = getattr(error, "inner_exception", None) or error
        parsed = status >= 400 and getattr(source, "status_code", None) == status
        self.data = getattr(source, "data", None) if parsed else None
        request_id = getattr(source, "request_id", None) if parsed else None
        # The parse exception may contain the entire response body.
        if 200 <= status < 300:
            code = "InvalidCredentialResponse"
            message = f"Upstream returned an invalid response (HTTP {status})"
        elif 300 <= status < 400:
            code = f"HTTP_{status}"
            message = f"Upstream returned an unexpected redirect (HTTP {status})"
        else:
            code = getattr(source, "code", None) if parsed else None
            if not code or code == "None":
                code = f"HTTP_{status}"
            message = f"Upstream returned HTTP {status} without a structured error response"
        super().__init__(code, message, request_id=request_id)
        if parsed:
            self.error_message = getattr(source, "message", None) or message


def _classify_transport_error(error):
    if isinstance(error, requests_errors.ConnectTimeout):
        return ErrorCode.CONNECT_TIME_OUT, "Connection to Alibaba Cloud EIAM timed out"
    if isinstance(error, requests_errors.ReadTimeout):
        return ErrorCode.READ_TIME_OUT, "Reading the Alibaba Cloud EIAM response timed out"
    if isinstance(error, requests_errors.SSLError):
        return ErrorCode.TLS_ERROR, "TLS validation or handshake with Alibaba Cloud EIAM failed"
    if isinstance(error, requests_errors.ProxyError):
        reason = error.args[0] if error.args else None
        if isinstance(reason, urllib3_errors.MaxRetryError):
            reason = reason.reason
        if isinstance(reason, urllib3_errors.ProxyError) and isinstance(
            reason.original_error, urllib3_errors.ConnectTimeoutError
        ) and not isinstance(reason.original_error, urllib3_errors.NewConnectionError):
            return ErrorCode.PROXY_CONNECT_ERROR, "Connection to the Alibaba Cloud EIAM proxy timed out"
        return ErrorCode.PROXY_ERROR, "Connection through the Alibaba Cloud EIAM proxy failed"
    if isinstance(error, requests_errors.ConnectionError):
        reason = error.args[0] if error.args else None
        if isinstance(reason, urllib3_errors.MaxRetryError):
            reason = reason.reason
        if isinstance(reason, urllib3_errors.NameResolutionError):
            return ErrorCode.DNS_RESOLUTION_ERROR, "DNS resolution for Alibaba Cloud EIAM failed"
        if isinstance(reason, urllib3_errors.NewConnectionError):
            if isinstance(reason.__cause__, ConnectionRefusedError):
                return ErrorCode.CONNECTION_REFUSED, "Connection to Alibaba Cloud EIAM was refused"
            return ErrorCode.CONNECT_ERROR, "Connection to Alibaba Cloud EIAM failed"
    return "PluginRequestFailed", "Alibaba Cloud token request failed"


def _with_core(function, core):
    namespace = {**function.__globals__, "DaraCore": core}
    vendor_agent = namespace.get("_UserAgent")
    if vendor_agent is not None:
        # Tea 0.4.9 wraps the merged header again after signing. Keep the signed
        # value and leave credential handling and other Tea clients untouched.
        class RequestUserAgent(vendor_agent):
            @staticmethod
            def apply_user_agent_for_auth_type_with_snapshot(*args, **kwargs) -> None:
                """Keep the User-Agent selected before signing."""

        namespace["_UserAgent"] = RequestUserAgent
    return FunctionType(
        function.__code__, namespace,
        function.__name__, function.__defaults__, function.__closure__,
    )


def call_with_error_metadata(method, *args, https_proxy=None):
    """Run the vendor method with a request-local view of its transport."""
    if https_proxy:
        try:
            proxy = parse_url(https_proxy)
        except urllib3_errors.LocationParseError:
            proxy = None
        if proxy is None or proxy.scheme not in ("http", "https") or not proxy.host:
            raise CredentialException("InvalidProxyConfiguration", "Invalid Alibaba Cloud EIAM HTTPS proxy")

    function = method.__func__
    vendor_core = function.__globals__["DaraCore"]
    response_status = None
    response_headers = None
    response_hint = None
    transport_error = None

    class RequestSession:
        def __init__(self, session):
            self._session = session

        def send(self, request, **options):
            nonlocal transport_error
            # Replace Darabonba's proxy selection at send time. An empty dict
            # keeps requests.Session.send from consulting proxy environment variables.
            options["proxies"] = {"https": https_proxy} if https_proxy else {}
            options["allow_redirects"] = False
            try:
                return self._session.send(request, **options)
            except requests_errors.RequestException as error:
                transport_error = _classify_transport_error(error)
                raise

    class RequestCore(vendor_core):
        @staticmethod
        def _get_session(*args, **kwargs):
            return RequestSession(vendor_core._get_session(*args, **kwargs))

    dispatch = vendor_core.do_action
    if isinstance(dispatch, FunctionType) and dispatch.__globals__.get("DaraCore") is vendor_core:
        dispatch = _with_core(dispatch, RequestCore)

    class ResponseAwareCore(vendor_core):
        @staticmethod
        def do_action(request, runtime):
            nonlocal response_status, response_headers, response_hint, transport_error
            response_status = response_headers = None
            response_hint = None
            transport_error = None
            # A false value would make Darabonba fall back to its DEBUG environment setting.
            response = dispatch(request, {**(runtime or {}), "debug": "off"})
            response_status = response.status_code
            response_headers = response.headers
            if _retry_metadata is not None:
                raw = getattr(getattr(response, "response", None), "raw", None)
                original_headers = getattr(raw, "headers", None)
                response_hint = _retry_metadata.retry_hint(
                    response_status, original_headers if isinstance(original_headers, Mapping) else response_headers,
                    "plugin", allow_any_status=True,
                )
            return response

    # Tea has no per-client transport hook for these methods. Rebind only this
    # invocation, leaving signing, retry options and other clients untouched.
    invoke = _with_core(function, ResponseAwareCore)
    try:
        response = invoke(method.__self__, *args)
    except Exception as error:
        if response_status is not None and 200 <= response_status < 600:
            failure = _ResponseError(response_status, response_headers, error)
            if _retry_metadata is not None:
                _retry_metadata.attach_retry_hint(failure, response_hint)
                failure._retry_hint_sampled = True
        elif transport_error is not None:
            code, message = transport_error
            failure = CredentialException(str(code), message)
        else:
            raise
    else:
        if response_status is not None and 300 <= response_status < 400:
            raise _ResponseError(response_status, response_headers)
        if response_status is not None and 200 <= response_status < 300:
            body = response.get("body")
            if (
                response_status == 200 and isinstance(body, Mapping)
                and body.get("code") in (401, "401") and not body.get("TokenResponse")
            ):
                failure = _ResponseError(401, response_headers)
                failure.data = body
                raise failure
            if body is not None and not isinstance(body, Mapping):
                raise _ResponseError(response_status, response_headers)
        return response
    raise failure
