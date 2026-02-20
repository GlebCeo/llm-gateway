import os
import time
import json
import uuid
import httpx
import structlog
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, Depends
from fastapi.responses import StreamingResponse
from prometheus_fastapi_instrumentator import Instrumentator
from sqlalchemy.future import select
from sqlalchemy.ext.asyncio import AsyncSession

# Внутренние модули приложения
from app.schemas import ChatCompletionRequest
from app.gateway import process_llm_request, redis_client
from app.database import engine, Base, get_db
from app.models import User

logger = structlog.get_logger()
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "sk-dummy-key")

# Событие lifespan: создает таблицы в Postgres при запуске приложения
@asynccontextmanager
async def lifespan(app: FastAPI):
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield

# Инициализация FastAPI
app = FastAPI(title="LLM Gateway", version="1.0.0", lifespan=lifespan)

# Включаем сбор метрик для Prometheus/Grafana
Instrumentator().instrument(app).expose(app)


# --- ЗАВИСИМОСТИ И СЕРВИСЫ ---

async def get_current_user(req: Request, db: AsyncSession = Depends(get_db)) -> User:
    """Аутентификация: проверяет Bearer токен в базе данных Postgres"""
    auth_header = req.headers.get("Authorization")
    if not auth_header or not auth_header.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid API key")
    
    api_key = auth_header.replace("Bearer ", "")
    
    # Ищем юзера в базе
    result = await db.execute(select(User).where(User.api_key == api_key))
    user = result.scalars().first()
    
    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="Invalid API key")
    
    return user

async def check_rate_limit(user: User):
    """Ограничение запросов (Rate Limit) на основе тарифа пользователя (Redis)"""
    # Лимиты в минуту: 100 для Pro, 10 для Free
    limit = 100 if user.tier == "pro" else 10 
    
    key = f"rate_limit:{user.api_key}:{int(time.time() // 60)}"
    current = await redis_client.incr(key)
    
    if current == 1:
        await redis_client.expire(key, 60)
        
    if current > limit:
        logger.warning("rate_limit_exceeded", api_key=user.api_key, tier=user.tier)
        raise HTTPException(status_code=429, detail=f"Rate limit exceeded for {user.tier} tier.")

async def stream_openai_response(request_data: dict):
    """Асинхронный генератор для проксирования Server-Sent Events (Streaming) напрямую клиенту"""
    headers = {
        "Authorization": f"Bearer {OPENAI_API_KEY}",
        "Content-Type": "application/json"
    }
    async with httpx.AsyncClient() as client:
        async with client.stream(
            "POST", 
            "https://api.openai.com/v1/chat/completions", 
            json=request_data, 
            headers=headers
        ) as response:
            if response.status_code != 200:
                yield f"data: {json.dumps({'error': 'Upstream LLM error'})}\n\n"
                return
            
            async for chunk in response.aiter_bytes():
                yield chunk


# --- ЭНДПОИНТЫ ---

@app.post("/v1/admin/users")
async def create_user(username: str, tier: str = "free", db: AsyncSession = Depends(get_db)):
    """Админский эндпоинт: регистрирует клиента и выдает ему API-ключ"""
    # Генерируем ключ в стиле OpenAI
    new_api_key = f"sk-gw-{uuid.uuid4().hex}"
    new_user = User(username=username, api_key=new_api_key, tier=tier)
    
    db.add(new_user)
    await db.commit()
    await db.refresh(new_user)
    
    return {
        "username": new_user.username, 
        "api_key": new_user.api_key, 
        "tier": new_user.tier
    }

@app.post("/v1/chat/completions")
async def chat_completions(
    request: ChatCompletionRequest, 
    user: User = Depends(get_current_user)
):
    """Основной эндпоинт проксирования: совместим с OpenAI"""
    
    # 1. Проверяем Rate Limit для авторизованного юзера
    await check_rate_limit(user)
    
    request_dict = request.model_dump(exclude_none=True)
    
    # 2. Если клиент запросил стриминг (генерация по токенам)
    if request_dict.get("stream", False):
        logger.info("streaming_request_started", user=user.username, tier=user.tier)
        return StreamingResponse(
            stream_openai_response(request_dict), 
            media_type="text/event-stream"
        )
    
    # 3. Обычный запрос (обрабатывается через кэш и ретраи)
    try:
        logger.info("standard_request_started", user=user.username, tier=user.tier)
        response = await process_llm_request(request)
        return response
    except Exception as e:
        logger.error("gateway_error", error=str(e), user=user.username)
        raise HTTPException(status_code=502, detail="Bad Gateway: LLM Provider is down")