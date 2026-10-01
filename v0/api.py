"""v0 Step 5: one synchronous endpoint. Run with:

    uvicorn api:app --reload
"""

from fastapi import FastAPI
from pydantic import BaseModel, Field

from pipeline import run_pipeline

app = FastAPI(title="Research Data Discovery Agent (v0)")


class SearchRequest(BaseModel):
    topic: str = Field(min_length=3)
    limit: int = Field(default=10, ge=1, le=25)


@app.post("/search")
def search(req: SearchRequest) -> dict:
    # Deliberately blocking: the slowness felt here motivates the v1 async rework.
    results = run_pipeline(req.topic, req.limit)
    return {"topic": req.topic, "count": len(results), "results": results}
