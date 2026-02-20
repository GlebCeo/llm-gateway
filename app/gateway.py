import json
import httpx
import hashlib
import os
from redis.asyncio import Redis
from tenacity import retry, stop_after_attempt, wait_exponential
from app.schemas import ChatCompletionRequest
import structlog

logger = structlog.get_logger()
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

redis_client = Redis.from_url(REDIS_URL, decode_responses=True)

# Генерация ключа кэша на основе запроса
def generate_cache_key(req: ChatCompletionRequest) -> str:
    req_str = json.dumps(req.model_dump(), sort_keys=True)
    return f"llm_cache:{hashlib.sha256(req_str.encode()).hexdigest()}"

# Ретраи: максимум 3 попытки, экспоненциальная задержка 1-4 секунды
@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=4))
async def call_openai(request_data: dict) -> dict:
    headers = {
        "Authorization": f"Bearer {OPENAI_API_KEY}",
        "Content-Type": "application/json"
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            "https://api.openai.com/v1/chat/completions",
            json=request_data,
            headers=headers
        )
        response.raise_for_status() 
        return response.json()

async def process_llm_request(req: ChatCompletionRequest) -> dict:
    cache_key = generate_cache_key(req)
    
    # 1. Проверяем кэш
    cached_response = await redis_client.get(cache_key)
    if cached_response:
        logger.info("cache_hit", key=cache_key)
        resp = json.loads(cached_response)
        resp["system_fingerprint"] = "cached_by_gateway" # Подсказка, что это из кэша
        return resp

    # 2. Фолбэк на API с ретраями
    logger.info("cache_miss", key=cache_key)
    response_data = await call_openai(req.model_dump(exclude_none=True))
    
    # 3. Сохраняем в кэш (TTL 1 час)
    await redis_client.setex(cache_key, 3600, json.dumps(response_data))
    
    return response_data