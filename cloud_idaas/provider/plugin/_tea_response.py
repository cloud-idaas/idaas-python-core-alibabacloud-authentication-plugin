"""Preserve HTTP error metadata before the Tea client parses the response."""

from collections.abc import Mapping
from types import FunctionType

from cloud_idaas.core import CredentialException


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
            detail = getattr(source, "message", None) if parsed else None
            message = detail or f"Upstream returned HTTP {status} without a structured error response"
        super().__init__(code, message, request_id=request_id)


class _NoRedirectSession:
    """Send through the vendor pool without replaying authenticated requests."""

    def __init__(self, session):
        self._session = session

    def send(self, request, **options):
        options["allow_redirects"] = False
        return self._session.send(request, **options)


def _with_core(function, core):
    return FunctionType(
        function.__code__, {**function.__globals__, "DaraCore": core},
        function.__name__, function.__defaults__, function.__closure__,
    )


def call_with_error_metadata(method, *args):
    """Run the vendor method with a request-local view of its transport."""
    function = method.__func__
    vendor_core = function.__globals__["DaraCore"]
    response_status = None
    response_headers = None

    class RequestCore(vendor_core):
        @staticmethod
        def _get_session(*args, **kwargs):
            return _NoRedirectSession(vendor_core._get_session(*args, **kwargs))

    dispatch = vendor_core.do_action
    if isinstance(dispatch, FunctionType) and dispatch.__globals__.get("DaraCore") is vendor_core:
        dispatch = _with_core(dispatch, RequestCore)

    class ResponseAwareCore(vendor_core):
        @staticmethod
        def do_action(request, runtime):
            nonlocal response_status, response_headers
            response_status = response_headers = None
            # A false value would make Darabonba fall back to its DEBUG environment setting.
            response = dispatch(request, {**(runtime or {}), "debug": "off"})
            response_status = response.status_code
            response_headers = response.headers
            return response

    # Tea has no per-client transport hook for these methods. Rebind only this
    # invocation, leaving signing, retry options and other clients untouched.
    invoke = _with_core(function, ResponseAwareCore)
    try:
        response = invoke(method.__self__, *args)
    except Exception as error:
        if response_status is None or not 200 <= response_status < 600:
            raise
        failure = _ResponseError(response_status, response_headers, error)
    else:
        if response_status is not None and 300 <= response_status < 400:
            raise _ResponseError(response_status, response_headers)
        if response_status is not None and 200 <= response_status < 300:
            body = response.get("body")
            if body is not None and not isinstance(body, Mapping):
                raise _ResponseError(response_status, response_headers)
        return response
    raise failure
