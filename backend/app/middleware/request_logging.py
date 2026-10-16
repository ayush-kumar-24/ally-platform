import time
import uuid
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from app.core.logger import logger


def route_template(request: Request) -> str:
    """`/api/v1/reports/shared/{token}/view` for a matched route; "unmatched"
    when nothing matched (a 404 path is attacker-chosen text).

    Built from the request's own path parameters, replacing each segment that
    IS a parameter value with `{name}`, so it works for every router and mount
    without depending on how the route object stores its template.
    """
    if request.scope.get("endpoint") is None:
        return "unmatched"
    params = {str(v): k for k, v in (request.scope.get("path_params") or {}).items()}
    segments = request.url.path.split("/")
    return "/".join("{" + params[s] + "}" if s in params else s for s in segments)


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        request_id = str(uuid.uuid4())
        request.state.request_id = request_id
        start = time.perf_counter()

        response = await call_next(request)

        duration_ms = round((time.perf_counter() - start) * 1000, 2)

        # Set by the auth dependency during the request, so it is only present
        # on authenticated routes -- which is exactly when it is worth having.
        extra = {
            "request_id": request_id,
            # The route TEMPLATE, never the concrete path (D-64): a share link
            # is /reports/shared/<token>, and the token is the credential.
            "path": route_template(request),
            "method": request.method,
            "status_code": response.status_code,
            "duration_ms": duration_ms,
        }
        founder_id = getattr(request.state, "founder_id", None)
        if founder_id:
            extra["founder_id"] = founder_id

        logger.info("Request handled", extra=extra)
        response.headers["X-Request-ID"] = request_id
        return response