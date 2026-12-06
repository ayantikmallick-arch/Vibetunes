import os
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

# Ordered/configured OpenAI-compatible providers read strictly from environment variables
_PROVIDER_SPECS = [
    ("groq", "OPENAI_GROQ_API_KEYS", "OPENAI_GROQ_BASE_URL", "https://api.groq.com/openai/v1", "llama-3.1-8b-instant"),
    ("sambanova", "OPENAI_SAMBANOVA_API_KEYS", "OPENAI_SAMBANOVA_BASE_URL", "https://api.sambanova.ai/v1", "Meta-Llama-3.1-8B-Instruct"),
    ("cloudflare", "OPENAI_CLOUDFLARE_API_KEYS", "OPENAI_CLOUDFLARE_BASE_URL", "", "@cf/meta/llama-3.1-8b-instruct"),
    ("deepseek", "OPENAI_DEEPSEEK_API_KEYS", "OPENAI_DEEPSEEK_BASE_URL", "https://api.deepseek.com", "deepseek-chat"),
    ("openrouter", "OPENAI_OPENROUTER_API_KEYS", "OPENAI_OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1", "meta-llama/llama-3.1-8b-instruct:free"),
    ("huggingface", "OPENAI_HUGGINGFACE_API_KEYS", "OPENAI_HUGGINGFACE_BASE_URL", "https://router.huggingface.co/v1", "meta-llama/Llama-3.1-8B-Instruct"),
]


def get_configured_providers() -> list[dict]:
    providers = []
    for name, key_env, url_env, default_url, default_model in _PROVIDER_SPECS:
        raw_keys = os.environ.get(key_env, "").strip()
        base_url = (os.environ.get(url_env, "") or default_url).strip().rstrip("/")
        if not raw_keys or not base_url:
            continue
        first_key = raw_keys.split(",")[0].strip()
        if first_key:
            providers.append({
                "name": name,
                "api_key": first_key,
                "base_url": base_url,
                "model": os.environ.get(f"OPENAI_{name.upper()}_MODEL", default_model),
            })
    return providers


def _call_openai_compat(provider: dict, prompt: str, timeout_sec: float = 0.42) -> str:
    r = requests.post(
        f"{provider['base_url']}/chat/completions",
        headers={
            "Authorization": f"Bearer {provider['api_key']}",
            "Content-Type": "application/json",
        },
        json={
            "model": provider["model"],
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.1,
            "max_tokens": 48,
        },
        timeout=timeout_sec,
    )
    if r.status_code != 200:
        return ""
    data = r.json() if r.content else {}
    choices = data.get("choices") or []
    if not choices:
        return ""
    return ((choices[0].get("message") or {}).get("content") or "").strip()


def _call_gemini(prompt: str, timeout_sec: float = 0.42) -> str:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return ""
    r = requests.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/gemini-flash-lite-latest:generateContent?key={api_key}",
        json={"contents": [{"parts": [{"text": prompt}]}]},
        timeout=timeout_sec,
    )
    if r.status_code != 200:
        return ""
    data = r.json() if r.content else {}
    return ((((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or [{}])[0].get("text") or "").strip()


def fast_ai_complete(prompt: str, timeout_sec: float = 0.42) -> str:
    """Routes through central Rotato gateway first, then races direct providers if needed."""
    try:
        from rotato_client import route_chat
        txt, _ = route_chat(prompt, task="fast_query", timeout_sec=max(timeout_sec, 1.8))
        if txt:
            return txt
    except Exception:
        pass
    providers = get_configured_providers()
    tasks = []
    with ThreadPoolExecutor(max_workers=max(1, len(providers) + 1)) as pool:
        for p in providers:
            tasks.append(pool.submit(_call_openai_compat, p, prompt, timeout_sec))
        if os.environ.get("GEMINI_API_KEY", "").strip():
            tasks.append(pool.submit(_call_gemini, prompt, timeout_sec))
        if not tasks:
            return ""
        try:
            for fut in as_completed(tasks, timeout=timeout_sec + 0.08):
                try:
                    txt = fut.result()
                    if txt:
                        return txt
                except Exception:
                    continue
        except Exception:
            pass
    return ""
