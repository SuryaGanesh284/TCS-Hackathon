from fastapi import APIRouter

from app.schemas import AssistantQueryRequest, AssistantQueryResponse, AssistantSuggestionsResponse
from app.services import assistant as assistant_service

router = APIRouter(prefix="/assistant", tags=["Planning Assistant"])


@router.get("/suggestions", response_model=AssistantSuggestionsResponse)
def get_suggestions() -> AssistantSuggestionsResponse:
    return assistant_service.get_suggestions()


@router.post("/query", response_model=AssistantQueryResponse)
def query_assistant(payload: AssistantQueryRequest) -> AssistantQueryResponse:
    return assistant_service.answer_query(payload)
