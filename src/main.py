from fastapi import FastAPI, HTTPException

from src.agent import run_dispute_agent
from src.config import settings
from src.schemas import CustomerDisputeInput, DisputeResponseWithTrace


app = FastAPI(title=settings.PROJECT_NAME)


@app.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok", "project": settings.PROJECT_NAME}


@app.post("/v1/disputes/resolve", response_model=DisputeResponseWithTrace)
async def resolve_dispute_endpoint(
    payload: CustomerDisputeInput,
) -> DisputeResponseWithTrace:
    try:
        return await run_dispute_agent(payload)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
