from starlette.responses import RedirectResponse, Response


UI_PATH = "/ui/"


def build_ui_redirect() -> RedirectResponse:
    return RedirectResponse(url=UI_PATH, status_code=307)


def apply_ui_cache_headers(path: str, response: Response) -> Response:
    if path.startswith("/ui"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response
