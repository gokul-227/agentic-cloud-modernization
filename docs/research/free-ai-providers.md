# Free AI/LLM API providers (no payment card), December 2026

Researched 2026-12-05. Nothing was signed up for. Limits change often. Each figure below names its source and date. "Unverified" means only third-party pages report it, so confirm it in the provider console before relying on it.

**Key changes in 2026 that affect the owner's other product:**
- **Mistral:** API keys on the free plan now return HTTP 402 (code 2314) until pay-as-you-go or Pro is enabled. Mistral's official docs confirm this.
- **Cerebras:** The permanent free tier ended 2026-07-16. It is now a $5, 30-day trial that needs a verified card.
- **GitHub Models:** Fully retired on 2026-07-30.
- **Hugging Face Inference Providers:** Free-account keys return 402 as of November 2026. This is a third-party test report.
- **Groq:** Llama 3.3 70B and 3.1 8B were removed from the free tier (2026-08-16).
- **SambaNova:** Stopped giving credits to new accounts (August 2026). Unverified.
- **OpenAI:** No free API. A $5 prepay is needed.

## Summary table

| Provider | Free terms | Card? | Tools | OpenAI-compatible base URL | Notable free models | Trains on free-tier input? | Commercial use | Usable for customer code? |
|---|---|---|---|---|---|---|---|---|
| Groq | 30 RPM, 1K RPD, 8K TPM, 200K TPD per model | No | Yes | `https://api.groq.com/openai/v1` | gpt-oss-120b, gpt-oss-20b, qwen3.8-27b (128K-class) | No (per third-party summary) | Yes | **Yes** |
| Cloudflare Workers AI | 10,000 Neurons/day, resets 00:00 UTC; about 300 RPM text | No (Workers Free) | Yes (tested on gpt-oss and Llama) | `https://api.cloudflare.com/client/v4/accounts/{id}/ai/v1` | gpt-oss-120b/20b, qwen2.5-coder-32b, qwen3.8-27b, kimi-k2.5, glm-4.7-flash, nemotron-3-120b; embeddings bge-m3, qwen3-embedding-0.6b, embeddinggemma-2 | No | Yes | **Yes** |
| Z.ai (GLM) | GLM-4.7-Flash, GLM-4.5-Flash, GLM-4.6V-Flash at $0. Limits shown only in the console | No (unverified) | Yes (live-tested) | `https://api.z.ai/api/paas/v4` | glm-4.7-flash (about 128K–200K) | No under API terms (third-party summary). Data is processed in China/Singapore | Yes | Conditional. Needs a legal check |
| NVIDIA API catalog (build.nvidia.com) | "Free Endpoint" models at about 40 RPM. NVIDIA does not publish limits | No (phone verification possible) | Yes | `https://integrate.api.nvidia.com/v1` | Llama, Nemotron, Qwen, DeepSeek, Kimi; nv-embed | Unclear. Sources conflict | **No.** Trial terms: prototyping/testing only, not production | Dev/eval only |
| OpenRouter `:free` | 20 RPM. 50 RPD, or 1,000 RPD once $10 of credits are bought | No | Model-dependent | `https://openrouter.ai/api/v1` | Changes often (about 19 free models). None of the June models remain free | **Varies.** Many free endpoints log or train on prompts | Yes | Only with "no training" data-policy filtering |
| Google Gemini (AI Studio) | Limits shown only in AI Studio. Flash/Flash-Lite and Gemma models are free | No | Yes | `https://generativelanguage.googleapis.com/v1beta/openai/` | Gemini 3.x Flash (1M context), gemini-embedding | **Yes.** Used to improve products, with human review (except EEA/CH/UK). Paid-only when serving EEA/UK users | Yes | **No**, unsuitable for customer code |
| Cohere trial key | 20 chat RPM, 2,000 embed inputs/min, 10 rerank RPM, **1,000 calls/month** | No | Yes | `https://api.cohere.ai/compatibility/v1` | command-a, embed-v4, rerank | No | **No.** Trial keys are not for production (third-party; Cohere's docs don't state it) | Dev only |
| Jina AI | 1M–10M one-time tokens. 100 RPM / 100K TPM on free keys | Unverified | n/a | Native REST | jina-embeddings-v5, reranker, code embeddings | Unverified | Toy plan is non-commercial | Dev only |
| Voyage AI | 200M one-time tokens on most models, 50M on specialised ones (MongoDB docs) | Unverified | n/a | Native REST | voyage-4, voyage-code-3 | No | Yes | Yes (once exhausted, pay or switch) |
| Alibaba Model Studio (Qwen) | About 1M tokens per model for 90 days (Singapore region) | No (unverified) | Yes | `https://dashscope-intl.aliyuncs.com/compatible-mode/v1` | qwen3.x-max, qwen-coder | Unverified | Yes | Trial only |
| Fireworks | $1 one-time credit, 10 RPM until a card is added | No | Yes | `https://api.fireworks.ai/inference/v1` | Many open models | No | Yes | Trial only |
| Hyperbolic | $1 trial | No (unverified) | Yes | `https://api.hyperbolic.xyz/v1` | Llama 3.3 70B | Unverified | Yes | Trial only |
| Moonshot/Kimi | CNY 15 voucher, 3 months | No (unverified) | Yes | `https://api.moonshot.ai/v1` | kimi-k3 | Unverified | Yes | Trial only |
| Ollama / llama.cpp / vLLM (local or self-hosted) | Unlimited. Limited only by hardware | No | Yes (model-dependent) | `http://localhost:11434/v1`; llama-server `:8080/v1`; vLLM `:8000/v1` | qwen2.5/3-coder, gpt-oss-20b, devstral, nomic-embed-text, bge-m3 | No (stays local) | Yes (check each model licence) | **Yes**, best for privacy |

**Paid only, with no card-free tier:** Mistral, OpenAI, Anthropic, xAI, Together, DeepSeek, Chutes, Featherless, Perplexity, Hugging Face (as of November 2026), Cerebras (trial needs a card), Nebius/Scaleway/OVH (card), SambaNova (no new credits), GitHub Models (retired).

**Not verified:** Kluster.ai, LLM7, Nomic hosted API and Vercel AI Gateway ($5/month credit; card status unverified). Treat these as unknown.

## Per-provider notes

### Groq
- **Limits:** The limits table on console.groq.com/docs/rate-limits (fetched 2026-12-05) is labelled "Developer plan base limits". Third-party nightly tests report the same numbers on the free plan: 30 RPM, 1K RPD, 8K TPM, 200K TPD for gpt-oss-120b, gpt-oss-20b and qwen3.8-27b.
- **Performance:** Fastest time to first token (about 0.2 s). Tool calling passed 3 of 3 tests (klymentiev.com, 2026-12-05).
- **Fit:** The 8K TPM cap is the binding constraint for long code contexts. A single 30K-token prompt exceeds the per-minute budget.

### Cloudflare Workers AI
- **Allowance:** 10,000 Neurons/day free on Workers Free (developers.cloudflare.com/workers-ai/platform/pricing, 2026-12-05). Larger models cost more Neurons, so 10K Neurons buys roughly tens to low hundreds of large-model calls.
- **Models:** Good set of coder and embedding models. Several frontier models (kimi-k2.7-code, glm-5.x, deepseek-v4) are marked paid.
- **Data:** Cloudflare does not train on customer inputs.

### Z.ai (GLM)
- **Free models:** The Flash models are $0 (docs.z.ai pricing, 2026-12-05). GLM-4.7-Flash is a strong coding/agent model.
- **Endpoints:** OpenAI-compatible; an Anthropic-compatible endpoint also exists.
- **Risk:** Data residency (China-linked). Get legal sign-off before sending customer code.

### NVIDIA API catalog
- **Terms:** Governed by the NVIDIA API Trial Terms: "limited trial purposes only… not in production".
- **Limits:** NVIDIA staff say per-model limits are not published.
- **Fit:** Good for evaluating models, not for production routing.

### OpenRouter
- **Limits:** 20 RPM; 50/day under $10 of credits purchased, 1,000/day at $10 or more (openrouter.ai/docs/api-reference/limits, 2026-12-05).
- **Data:** Training policy depends on each free model's provider. Set `provider.data_collection: "deny"` and accept fewer models.
- **Model churn:** The free model list changes frequently, so pin by capability, not by name.

### Google Gemini
- **Data use:** AI Studio terms (aistudio.google.com/docs/terms, 2026-12-05) say Unpaid Services content is used to improve Google products and may be read by human reviewers. The terms say: "Do not submit sensitive, confidential... information." Apps serving EEA/CH/UK users must use Paid Services.
- **Limits:** No longer published; they are shown only in the console.
- **Verdict:** **Do not send customer code to the free tier.** Only public or synthetic data.

### Mistral
- **Status:** The Studio tier docs (docs.mistral.ai/deployment/laplateforme/tier, 2026-12-05) say Free mode includes no API usage: keys fail with 402 code 2314 until pay-as-you-go/Pro.
- **Action:** Remove Mistral from the free routing in the other product.

### Cerebras
- **Terms:** Free Trial is $5 that expires after 30 days (inference-docs.cerebras.ai rate-limits page, 2026-12-05). A verified card is required since 2026-07-16 (third-party).
- **Action:** Remove from card-free routing.

### Cohere
- **Limits:** Trial keys: 1,000 calls/month, 20 chat RPM, 2,000 embed inputs/min (docs.cohere.com/docs/rate-limits, 2026-12-05). A third-party source says trial keys may not be used for production or commercial purposes; Cohere's rate-limits page doesn't state this.
- **Fit:** Good for dev/CI rerank and embedding experiments.

### Embedding-only providers
- **Voyage:** Large one-time free grant (200M tokens). Includes voyage-code-3, which suits code retrieval.
- **Jina:** Small free grant; the Toy plan is non-commercial.
- **Nomic:** Use nomic-embed-text locally through Ollama instead of the hosted API.

### Local options
- **Ollama:** OpenAI-compatible at `/v1`, with tool calling.
- **llama.cpp:** `llama-server` exposes OpenAI-compatible `/v1` with `--jinja` tool calling.
- **vLLM:** OpenAI server with `--enable-auto-tool-choice`.
- **Fit:** Zero data exposure, so this is the default for customer code when hardware allows. The Oracle free ARM VM (24 GB) can run a 7–14B coder or an embedding model on CPU.

## Recommended routing for the model gateway

**Rule:** Customer code never goes to a provider whose free tier trains on inputs or is trial/non-production. These are **unsuitable for customer code:** Gemini free tier, OpenRouter free endpoints that log, NVIDIA trial, Cohere trial, and Jina Toy. Z.ai needs legal review.

| Task | Primary | Fallback order |
|---|---|---|
| Planning / agentic coding (tools, long context) | Groq gpt-oss-120b. Chunk prompts to stay under 8K TPM, or use for short turns | Cloudflare gpt-oss-120b / qwen3.8-27b → Cloudflare kimi-k2.5 → local Ollama qwen-coder/gpt-oss-20b → (legal OK) Z.ai glm-4.7-flash |
| Long-context code reading (>30K tokens) | Local Ollama/vLLM (no TPM cap) | Cloudflare (Neuron-limited) → OpenRouter `:free` with data_collection=deny |
| Review | Cloudflare qwen3.8-27b or gpt-oss-120b (a different model family from the coder) | Groq qwen3.8-27b → local |
| Cheap classification / routing | Groq gpt-oss-20b | Cloudflare llama-3.1-8b / granite-4.0-h-micro → local small model |
| Embeddings (code) | Local Ollama nomic-embed-text or bge-m3 | Cloudflare bge-m3 / qwen3-embedding-0.6b → Voyage voyage-code-3 (one-time grant) |
| Dev/eval only, never customer data | Gemini free, NVIDIA catalog, Cohere trial, OpenRouter free | n/a |

**Gateway behaviour:**
- Enforce per-provider budgets (RPM, TPM, daily) in the gateway.
- On 429/402, fall to the next provider and honour Retry-After.
- Tag each request `data_class=customer|public`. Allow only the "Usable = Yes" providers for `customer`.
- Re-verify these limits monthly. 2026 saw five providers withdraw their free tiers.

## Sources (all accessed 2026-12-05)
- https://console.groq.com/docs/rate-limits
- https://inference-docs.cerebras.ai/support/rate-limits
- https://openrouter.ai/docs/api-reference/limits
- https://developers.cloudflare.com/workers-ai/platform/pricing/
- https://docs.z.ai/guides/overview/pricing
- https://aistudio.google.com/docs/terms , https://aistudio.google.com/docs/rate-limits
- https://docs.mistral.ai/deployment/laplateforme/tier/
- https://docs.cohere.com/docs/rate-limits
- https://github.blog/changelog/2026-07-30-github-models-is-now-retired/
- https://forums.developer.nvidia.com/t/nvidia-nim-faq/300317
- https://www.mongodb.com/docs/voyageai/management/billing/ , https://jina.ai/embeddings
- Third-party aggregators (cross-check only): https://klymentiev.com/blog/free-llm-api (nightly tests, 2026-12-05), https://plugsky.com/free-llm-api (2026-11-19), https://openrouter.ai/blog/tutorials/free-llm-apis-compared/
