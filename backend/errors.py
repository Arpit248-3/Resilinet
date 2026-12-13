from uuid import UUID

from fastapi.responses import JSONResponse

from backend.schemas import ErrorDetail, ErrorResponse


class Problem(Exception):
    def __init__(self, status: int, code: str):
        self.status = status
        self.code = code


def error(status: int, code: str, correlation_id: UUID) -> JSONResponse:
    payload = ErrorResponse(
        schema_version=1,
        error=ErrorDetail(
            code=code, message=code.replace("_", " ").capitalize(), correlation_id=correlation_id
        ),
    )
    headers = {"WWW-Authenticate": "Bearer"} if status == 401 else {}
    if code == "database_busy":
        headers["Retry-After"] = "1"
    if status == 429:
        headers["Retry-After"] = "60"
    return JSONResponse(payload.model_dump(mode="json"), status, headers=headers)
