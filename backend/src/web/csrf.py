from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

HEADER = "x-requested-with"
VALUE = "pandaemonium"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


class RequireAppHeader(BaseHTTPMiddleware):
    """
    Refuses changing API requests without `X-Requested-With: pandaemonium`. A foreign page cannot set
    that header on a cross-site request without a CORS preflight the server does not allow, so
    together with the `SameSite=Lax` cookie this blocks cross-site request forgery.
    """

    async def dispatch(self, request: Request, call_next):
        if (request.method not in SAFE_METHODS and request.url.path.startswith("/api/")
                and request.headers.get(HEADER) != VALUE):
            return JSONResponse({"detail": "auth.missingHeader"}, status_code=403)
        return await call_next(request)
