from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import StreamingResponse
import httpx
from sqlalchemy import delete, select
from pydantic import ValidationError

from ai_template.config import settings
from ai_template.database import AsyncSessionLocal
from ai_template.dependencies import CurrentUserDep, DBDep
from ai_template.llm import ask_ollama, stream_ollama
from ai_template.models import ChatMessage
from ai_template.schemas import ChatHistoryResponse, ChatRequest, ChatResponse, ChatUpdate, ExtractRequest, ExtractResponse





router = APIRouter(prefix="/chat", tags=["Chat"])


@router.post("", response_model=ChatResponse)
async def chat(request: ChatRequest, current_user: CurrentUserDep, db: DBDep):
    query = (
        select(ChatMessage)
        .where(ChatMessage.user_id == current_user.id)
        .order_by(ChatMessage.created_at.desc())
        .limit(5)
    )
    result = await db.execute(query)
    recent_messages = result.scalars().all()

    if recent_messages:
        context = ""
        for msg in reversed(recent_messages):
            context += f"User: {msg.prompt}\nAI: {msg.response}\n"
        full_prompt = (
            f"Previous conversation:\n{context}\nCurrent question:\nUser: {request.prompt}"
        )
    else:
        full_prompt = request.prompt

    try:
        ai_data = await ask_ollama(full_prompt, temperature = request.temperature, model = request.model)
    except httpx.HTTPError as e:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"AI service is currently unavailable: {str(e)}",
        )

    chat_message = ChatMessage(
        user_id = current_user.id,
        prompt = request.prompt,
        response = ai_data["response"],
        model = ai_data["model"],
        prompt_tokens = ai_data["prompt_tokens"],
        completion_tokens = ai_data["completion_tokens"],
        cost = ai_data["cost"]
    )

    db.add(chat_message)
    await db.commit()

    return ChatResponse(
        response = ai_data["response"],
        model = ai_data["model"],
        prompt_tokens = ai_data["prompt_tokens"],
        completion_tokens = ai_data["completion_tokens"],
        cost = ai_data["cost"]
        )


@router.get("/history", response_model=list[ChatHistoryResponse])
async def get_chat_history(
    db: DBDep,
    current_user: CurrentUserDep,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    query = (
        select(ChatMessage)
        .where(ChatMessage.user_id == current_user.id)
        .order_by(ChatMessage.created_at.desc())
        .offset(skip)
        .limit(limit)
    )
    result = await db.execute(query)
    return result.scalars().all()


@router.delete("/history", status_code=status.HTTP_204_NO_CONTENT)
async def delete_chat_history(current_user: CurrentUserDep, db: DBDep):
    query = delete(ChatMessage).where(ChatMessage.user_id == current_user.id)
    await db.execute(query)
    await db.commit()


@router.post("/stream")
async def chat_stream(
    request: ChatRequest, current_user: CurrentUserDep, db: DBDep
):
    query = (
        select(ChatMessage)
        .where(ChatMessage.user_id == current_user.id)
        .order_by(ChatMessage.created_at.desc())
        .limit(5)
    )
    result = await db.execute(query)
    recent_messages = result.scalars().all()

    if recent_messages:
        context = ""
        for msg in reversed(recent_messages):
            context += f"User: {msg.prompt}\nAI: {msg.response}\n"

        full_prompt = (
            f"Previous conversation:\n{context}\nCurrent question:\nUser: {request.prompt}"
        )
    else:
        full_prompt = request.prompt

    async def response_generator():
        full_response = ""
        try:
            async for chunk in stream_ollama(full_prompt):
                full_response += chunk
                yield chunk
        except httpx.HTTPError as e:
            yield f"\n[Error: AI service unavailable - {str(e)}]"
            return

        async with AsyncSessionLocal() as session:
            chat_message = ChatMessage(
                user_id=current_user.id,
                prompt=request.prompt,
                response=full_response,
                model=settings.ollama_model,
            )
            session.add(chat_message)
            await session.commit()

    return StreamingResponse(response_generator(), media_type="text/plain")


@router.delete("/history/{message_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_single_message(
    message_id: int, current_user: CurrentUserDep, db: DBDep
):
    query = select(ChatMessage).where(
        ChatMessage.id == message_id,
        ChatMessage.user_id == current_user.id,
    )
    result = await db.execute(query)
    record = result.scalar_one_or_none()

    if not record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Message not found or does not belong to this user",
        )

    await db.delete(record)
    await db.commit()


@router.patch("/history/{message_id}", response_model=ChatHistoryResponse)
async def update_prompt(
    message_id: int,
    update_data: ChatUpdate,
    db: DBDep,
    current_user: CurrentUserDep,
):
    query = select(ChatMessage).where(
        ChatMessage.user_id == current_user.id,
        ChatMessage.id == message_id,
    )
    result = await db.execute(query)
    record = result.scalars().first()

    if not record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Message not found!",
        )

    try:
        new_reply = await ask_ollama(update_data.prompt)
    except httpx.HTTPError as e:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"AI service is currently unavailable: {str(e)}",
        )

    record.prompt = update_data.prompt
    record.response = new_reply["response"]
    record.prompt_tokens = new_reply["prompt_tokens"]
    record.completion_tokens = new_reply["completion_tokens"]
    record.cost = new_reply["cost"]

    await db.commit()
    await db.refresh(record)

    return record

# model_json_schema(): کلاس پایتونی را به فرمتی تبدیل می‌کند که Ollama بفهمد.
# model_validate_json(): رشته‌ی JSON برگشتی را چک می‌کند و به آبجکت قابل‌استفاده در کد تبدیل می‌کند.
@router.post("/extract", response_model=ExtractResponse)
async def extract_ticket_info(
    request: ExtractRequest,
    current_user: CurrentUserDep,
):
    system_prompt = (
        "You are a customer support ticket analyzer. "
        "Analyze the ticket and accurately extract the category, sentiment, "
        "urgency, and a concise one-sentence summary strictly matching the JSON schema."
    )
    try:
        ai_data = await ask_ollama(
            prompt=request.text,
            system=system_prompt,
            temperature=0.0,
            response_format=ExtractResponse.model_json_schema(),
        )
        return ExtractResponse.model_validate_json(ai_data["response"])
    except httpx.HTTPError as e:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"AI service is currently unavailable: {str(e)}",
        )
    except ValidationError as e:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Model returned invalid structured output: {str(e)}",
        )