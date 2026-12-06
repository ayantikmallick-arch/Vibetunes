from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
import time
from typing import Generator

import requests

ROTATO_BASE_URL = os.environ.get("ROTATO_BASE_URL", "https://rotato-kg3t.onrender.com").strip().rstrip("/")
ROTATO_API_KEY = os.environ.get("ROTATO_API_KEY", "").strip()  # Optional if Rotato gateway auth is enabled

# Exact provider path profiles discovered from https://rotato-kg3t.onrender.com
PROVIDER_PROFILES = {
    "groq": {
        "name": "Groq",
        "format": "openai",
        "models_path": "/groq/models",
        "chat_path": "/groq/chat/completions",
        "default_model": "qwen/qwen3.8-27b",
        "strong_model": "qwen/qwen3.8-27b",
        "priority": 1,
        "active": True,
    },
    "sambanova": {
        "name": "SambaNova",
        "format": "openai",
        "models_path": "/sambanova/models",
        "chat_path": "/sambanova/chat/completions",
        "default_model": "MiniMax-M3.1-Flash",
        "strong_model": "gemma-4-31B-it",
        "priority": 2,
        "active": True,
    },
    "deepseek": {
        "name": "DeepSeek",
        "format": "openai",
        "models_path": "/deepseek/v1/models",
        "chat_path": "/deepseek/v1/chat/completions",
        "default_model": "deepseek-flash",
        "strong_model": "deepseek-v4-pro",
        "priority": 3,
        "active": True,
    },
    "openrouter": {
        "name": "OpenRouter",
        "format": "openai",
        "models_path": "/openrouter/models",
        "chat_path": "/openrouter/chat/completions",
        "default_model": "qwen/qwen4-35b-a3b",
        "strong_model": "qwen/qwen4-35b-a3b",
        "priority": 4,
        "active": True,
    },
    "huggingface": {
        "name": "HuggingFace",
        "format": "openai",
        "models_path": "/huggingface/models",
        "chat_path": "/huggingface/chat/completions",
        "default_model": "Qwen/Qwen3.8-27B",
        "strong_model": "Qwen/Qwen4-35B-A3B",
        "priority": 5,
        "active": True,
    },
    "cloudflare": {
        "name": "Cloudflare Workers AI",
        "format": "openai",
        "models_path": None,
        "chat_path": "/cloudflare/chat/completions",
        "default_model": "@cf/meta/llama-3.1-8b-instruct",
        "strong_model": "@cf/meta/llama-3.1-8b-instruct",
        "priority": 6,
        "active": True,
    },
    "gemini": {
        "name": "Gemini",
        "format": "gemini",
        "models_path": "/gemini/v1beta/models",
        "chat_path": "/gemini/v1beta/models/{model}:generateContent",
        "default_model": "gemini-flash-lite-latest",
        "strong_model": "gemini-2.5-flash",
        "priority": 7,
        "active": True,
    },
    "openai": {
        "name": "OpenAI",
        "format": "openai",
        "models_path": "/openai/v1/models",
        "chat_path": "/openai/v1/chat/completions",
        "default_model": "gpt-4o-mini",
        "strong_model": "gpt-4o",
        "priority": 8,
        "active": True,
    },
}

# Task-based intelligent routing table
TASK_ROUTES = {
    "fast_query": ["groq", "openrouter", "sambanova", "deepseek", "gemini"],
    "mood_analysis": ["groq", "openrouter", "sambanova", "deepseek", "gemini"],
    "playlist_generation": ["openrouter", "groq", "sambanova", "deepseek", "gemini"],
    "complex_recommendation": ["openrouter", "sambanova", "groq", "deepseek", "gemini"],
}

_METRICS = {
    pid: {
        "requests": 0,
        "successes": 0,
        "failures": 0,
        "lastLatencyMs": None,
        "lastError": "",
        "availableModels": [],
    }
    for pid in PROVIDER_PROFILES
}


def _headers() -> dict:
    h = {"Content-Type": "application/json", "User-Agent": "VibeTunes-Rotato-Gateway"}
    if ROTATO_API_KEY:
        h["Authorization"] = f"Bearer {ROTATO_API_KEY}"
    return h


def list_provider_models(provider_id: str, timeout_sec: float = 6.0) -> list[str]:
    prof = PROVIDER_PROFILES.get(provider_id)
    if not prof or not prof.get("models_path"):
        return [prof["default_model"]] if prof else []
    try:
        r = requests.get(f"{ROTATO_BASE_URL}{prof['models_path']}", headers=_headers(), timeout=timeout_sec)
        if r.status_code != 200:
            _METRICS[provider_id]["lastError"] = f"models HTTP {r.status_code}"
            return []
        data = r.json() if r.content else {}
        raw_list = data.get("data") or data.get("models") or []
        models = [m.get("id") or m.get("name") for m in raw_list if isinstance(m, dict) and (m.get("id") or m.get("name"))]
        _METRICS[provider_id]["availableModels"] = models[:25]
        return models
    except Exception as e:
        _METRICS[provider_id]["lastError"] = str(e)[:120]
        return []


def _pick_model(prof: dict, task: str, explicit_model: str | None) -> str:
    if explicit_model:
        return explicit_model
    if task == "complex_recommendation":
        return prof["strong_model"]
    return prof["default_model"]


def call_provider(
    provider_id: str,
    prompt: str,
    task: str = "mood_analysis",
    model: str | None = None,
    timeout_sec: float = 5.0,
    temperature: float = 0.25,
    max_tokens: int = 700,
    strict_model: bool = False,
) -> tuple[str | None, str | None, int]:
    """Call a single Rotato provider with safe 1-retry on 5xx and zero secret leakage."""
    prof = PROVIDER_PROFILES.get(provider_id)
    if not prof or not prof.get("active", True):
        return None, "provider_inactive", 0

    chosen_model = _pick_model(prof, task, model)
    m = _METRICS[provider_id]
    m["requests"] += 1
    t0 = time.perf_counter()

    for attempt in range(2):
        try:
            if prof["format"] == "gemini":
                path = prof["chat_path"].format(model=chosen_model)
                url = f"{ROTATO_BASE_URL}{path}"
                payload = {"contents": [{"parts": [{"text": prompt}]}]}
            else:
                url = f"{ROTATO_BASE_URL}{prof['chat_path']}"
                payload = {
                    "model": chosen_model,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": temperature,
                    "max_tokens": max_tokens,
                }

            r = requests.post(url, headers=_headers(), json=payload, timeout=timeout_sec)
            ms = int((time.perf_counter() - t0) * 1000)
            m["lastLatencyMs"] = ms

            if r.status_code == 200:
                data = r.json() if r.content else {}
                if prof["format"] == "gemini":
                    txt = ((((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or [{}])[0].get("text") or "").strip()
                else:
                    choices = data.get("choices") or []
                    txt = ((choices[0].get("message") or {}).get("content") or "").strip() if choices else ""
                if txt:
                    m["successes"] += 1
                    m["lastError"] = ""
                    return txt, None, ms
                m["failures"] += 1
                m["lastError"] = "empty_response"
                return None, "empty_response", ms

            err_msg = f"HTTP {r.status_code}"
            if r.status_code in (401, 402, 403, 404, 410, 429):
                m["failures"] += 1
                m["lastError"] = err_msg
                if strict_model:
                    return None, f"strict_model_failed:{err_msg}", ms
                return None, err_msg, ms
            if r.status_code >= 500 and attempt == 0:
                time.sleep(0.25)
                continue
            m["failures"] += 1
            m["lastError"] = err_msg
            return None, err_msg, ms
        except requests.RequestException as e:
            if attempt == 0:
                time.sleep(0.2)
                continue
            ms = int((time.perf_counter() - t0) * 1000)
            m["failures"] += 1
            m["lastLatencyMs"] = ms
            m["lastError"] = type(e).__name__
            return None, type(e).__name__, ms

    return None, "unknown_error", 0


def stream_provider(provider_id: str, prompt: str, model: str | None = None, timeout_sec: float = 15.0) -> Generator[str, None, None]:
    """Preserves SSE streaming responses from OpenAI-compatible Rotato providers."""
    prof = PROVIDER_PROFILES.get(provider_id)
    if not prof or prof["format"] != "openai" or not prof.get("active", True):
        return
    chosen_model = model or prof["default_model"]
    url = f"{ROTATO_BASE_URL}{prof['chat_path']}"
    payload = {
        "model": chosen_model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": True,
    }
    with requests.post(url, headers=_headers(), json=payload, stream=True, timeout=timeout_sec) as r:
        if r.status_code != 200:
            return
        for line in r.iter_lines(decode_unicode=True):
            if line:
                yield line + "\n"


def route_chat(
    prompt: str,
    task: str = "mood_analysis",
    preferred_provider: str | None = None,
    explicit_model: str | None = None,
    timeout_sec: float = 3.5,
) -> tuple[str | None, str | None]:
    """Intelligent model routing across Rotato providers with parallel fast-race."""
    if preferred_provider and explicit_model:
        txt, err, _ = call_provider(preferred_provider, prompt, task=task, model=explicit_model, timeout_sec=timeout_sec, strict_model=True)
        return txt, preferred_provider if txt else None

    order = list(TASK_ROUTES.get(task, TASK_ROUTES["mood_analysis"]))
    order = [pid for pid in order if PROVIDER_PROFILES.get(pid, {}).get("active", True)]
    order.sort(key=lambda pid: PROVIDER_PROFILES.get(pid, {}).get("priority", 99))
    if preferred_provider and preferred_provider in order:
        order.remove(preferred_provider)
        order.insert(0, preferred_provider)

    # Race top 2 active providers in parallel for ultra-fast response, then sequential fallback
    race_pids = order[:2]
    rest_pids = order[2:]
    if race_pids:
        with ThreadPoolExecutor(max_workers=len(race_pids)) as pool:
            futs = {pool.submit(call_provider, pid, prompt, task, None, timeout_sec): pid for pid in race_pids}
            try:
                for fut in as_completed(futs, timeout=timeout_sec + 0.2):
                    pid = futs[fut]
                    try:
                        txt, _, _ = fut.result()
                        if txt:
                            return txt, pid
                    except Exception:
                        continue
            except Exception:
                pass

    for pid in rest_pids:
        txt, _, _ = call_provider(pid, prompt, task=task, timeout_sec=timeout_sec)
        if txt:
            return txt, pid
    return None, None


def get_admin_snapshot() -> list[dict]:
    out = []
    for pid, prof in sorted(PROVIDER_PROFILES.items(), key=lambda kv: kv[1]["priority"]):
        m = _METRICS[pid]
        out.append({
            "id": pid,
            "name": prof["name"],
            "format": prof["format"],
            "active": prof["active"],
            "defaultModel": prof["default_model"],
            "strongModel": prof["strong_model"],
            "priority": prof["priority"],
            "availableModels": m["availableModels"],
            "requests": m["requests"],
            "successes": m["successes"],
            "failures": m["failures"],
            "lastLatencyMs": m["lastLatencyMs"],
            "lastError": m["lastError"],
        })
    return out


def update_provider_config(provider_id: str, active: bool | None = None, default_model: str | None = None, priority: int | None = None) -> bool:
    prof = PROVIDER_PROFILES.get(provider_id)
    if not prof:
        return False
    if active is not None:
        prof["active"] = bool(active)
    if default_model:
        prof["default_model"] = str(default_model).strip()
    if priority is not None:
        prof["priority"] = int(priority)
    return True
