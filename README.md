# 🚀 LLM API Gateway

A high-performance, production-ready API Gateway for Large Language Models (OpenAI, Anthropic, etc.). 
Designed to reduce LLM costs, prevent API abuse, and ensure zero-downtime reliability for AI applications.

## 🎯 Why this project?
When scaling LLM applications, direct calls to providers like OpenAI lead to rate-limit errors, high latency, and massive bills for duplicate queries. This gateway sits between your application and the LLM provider to solve these exact issues.

## ✨ Key Features
* **100% OpenAI Compatible:** Drop-in replacement. Just change the `base_url` in your OpenAI SDK.
* **Cost-Saving Caching (Redis):** Caches identical LLM responses. Drops latency from ~2000ms to <5ms and saves API costs.
* **Tenant Management (PostgreSQL):** Generate unique API keys for different users/clients.
* **Tier-Based Rate Limiting:** Enforce quotas (e.g., Free: 10 req/min, Pro: 100 req/min) using Redis Token Bucket.
* **Fault Tolerance:** Automated retries with exponential backoff for provider 5xx/429 errors.
* **Native Streaming (SSE):** Fully supports `stream: true` for real-time token generation.
* **Observability:** Built-in Prometheus metrics and Grafana dashboard out-of-the-box.

## 🏗 Architecture

```mermaid
graph LR
    App([Client App]) -->|POST /v1/chat/completions| GW[FastAPI Gateway]
    GW --> DB[(PostgreSQL: API Keys)]
    GW --> RL[(Redis: Rate Limits)]
    GW --> Cache[(Redis: Cache)]
    GW -->|Cache Miss| LLM[OpenAI API]
    
    Prometheus -->|Scrape| GW
    Grafana --> Prometheus