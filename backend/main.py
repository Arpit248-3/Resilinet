from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel

app = FastAPI(title="ResiliNet scaffold", version="0.1.0")


class Health(BaseModel, extra="forbid"):
    status: Literal["ok"]


@app.get("/api/v1/health", operation_id="getHealth")
def health() -> Health:
    return Health(status="ok")
