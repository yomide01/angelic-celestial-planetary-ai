"""The AI services he can use, and what each can be for him: brain, eyes, ears, voice, live mode, songs. One key covers everything a service offers.

A line: id, name, cost ("free" = has a plan that costs nothing, "paid"), address, page where the key is made, what it gives, extras.
The five with "yaml" are described model by model in config.yaml. All others are reached the OpenAI way and pick their best model themselves.
"""
from __future__ import annotations

import re

# families that can think and use tools, best first: how a model is chosen on a service that hosts many
OPEN = [r"kimi-k[2-9]", r"glm-[4-9]", r"deepseek[-/]?v[3-9]", r"qwen-?3", r"minimax-m[2-9]", r"gpt-oss-120b", r"nemotron-3", r"mistral-(large|medium)", r"llama-4|llama-3\.3-70b", r"gemma-[34]"]
CLOSED = [r"claude.*sonnet", r"gpt-[5-9]", r"gemini-[3-9].*flash", *OPEN]
NOT_CHAT = ["embed", "whisper", "tts", "audio", "realtime", "image", "dall", "moderation", "transcribe", "search", "instruct$", "codex", "sora", "ocr", "guard", "live", "voxtral", "rerank", "flux", "stable-diffusion",
            "video", "veo", "imagen", "speech", "lyria", "music", "parse", "reward", "safety", "-base$", "lora", "bge", "e5-", "kokoro", "orpheus", "robotics", "computer-use", "deep-research"]
SEES = re.compile(r"claude|gemini|gpt-(4o|4\.|[5-9])|grok-[4-9]|gemma-[34]|llama-4|pixtral|mistral-(medium|small|large)|vision|[-_/]vl|vl[-_]|-v(-|$)|omni|qwen-?3\.[5-9]|kimi-k(2\.[5-9]|[3-9])|glm-[4-9](\.\d)?v|nova-(lite|pro|premier)|reka|command-a-vision|step-[3-9]", re.I)

_KOKORO = {"british": ("bm_george", "bf_emma"), "american": ("am_michael", "af_heart"), "nigerian": ("bm_george", "bf_emma")}


def _p(id, name, cost, base, page, gives, env="", **more) -> dict:
    return {"id": id, "name": name, "cost": cost, "base_url": base, "url": page, "gives": gives.split(), "env": env or id.upper().replace("-", "_") + "_API_KEY", **more}


ALL = [
    # ── the best known ──
    _p("gemini", "Google Gemini", "free", "https://generativelanguage.googleapis.com/v1beta/openai/", "https://aistudio.google.com/apikey", "brain eyes ears voice live", yaml=True, payable=True,
       prefer=[r"^gemini-[\d.]+-flash$", r"^gemini-[\d.]+-pro", "^gemini-"], hear={"kind": "gemini"}, speak={"kind": "gemini"}, about="Thinks, sees, hears, speaks and runs live mode"),
    _p("openai", "OpenAI (ChatGPT models)", "paid", "https://api.openai.com/v1", "https://platform.openai.com/api-keys", "brain eyes ears voice", prefer=[r"^gpt-[\d.]+$", r"^gpt-[\d.]+-mini$", "^gpt-"],
       hear={"models": ["gpt-4o-transcribe", "whisper-1"]}, speak={"models": ["gpt-4o-mini-tts", "tts-1"], "voices": {"british": ("ash", "coral"), "american": ("ash", "coral"), "nigerian": ("ash", "coral")}, "manner": True}),
    _p("anthropic", "Anthropic Claude", "paid", "https://api.anthropic.com/v1/", "https://platform.claude.com/settings/keys", "brain eyes", prefer=["sonnet", "opus", "haiku"]),
    _p("groq", "Groq", "free", "https://api.groq.com/openai/v1", "https://console.groq.com/keys", "brain eyes ears voice", yaml=True, about="Answers fast and understands speech very well",
       hear={"models": ["whisper-large-v3", "whisper-large-v3-turbo"]}, speak={"models": ["canopylabs/orpheus-v1-english"], "voices": {"british": ("daniel", "hannah"), "american": ("troy", "autumn"), "nigerian": ("daniel", "hannah")}, "format": "wav"}),
    _p("openrouter", "OpenRouter (hundreds of models)", "free", "https://openrouter.ai/api/v1", "https://openrouter.ai/keys", "brain eyes", yaml=True, payable=True, prefer=CLOSED, about="One key for models of nearly every maker"),
    _p("nvidia", "NVIDIA", "free", "https://integrate.api.nvidia.com/v1", "https://build.nvidia.com/settings/api-keys", "brain", yaml=True, about="A strong brain with a generous allowance"),
    _p("xai", "xAI Grok", "paid", "https://api.x.ai/v1", "https://console.x.ai", "brain eyes ears voice", prefer=[r"^grok-[\d.]+$", "^grok-"], hear={"kind": "xai"}, speak={"kind": "xai"}),
    _p("mistral", "Mistral", "free", "https://api.mistral.ai/v1", "https://console.mistral.ai/api-keys", "brain eyes ears", prefer=["medium-latest", "large-latest", "small-latest"], hear={"models": ["voxtral-mini-latest"]}),
    _p("deepseek", "DeepSeek", "paid", "https://api.deepseek.com/v1", "https://platform.deepseek.com/api_keys", "brain", prefer=["chat", "deepseek"]),
    _p("sambanova", "SambaNova", "free", "https://api.sambanova.ai/v1", "https://cloud.sambanova.ai/apis", "brain eyes", yaml=True),
    _p("cerebras", "Cerebras", "free", "https://api.cerebras.ai/v1", "https://cloud.cerebras.ai", "brain", prefer=OPEN, about="Extremely fast"),
    _p("cohere", "Cohere", "free", "https://api.cohere.ai/compatibility/v1", "https://dashboard.cohere.com/api-keys", "brain", prefer=[r"^command-a-\d", "^command-a", "^command"]),
    _p("hf", "Hugging Face", "free", "https://router.huggingface.co/v1", "https://huggingface.co/settings/tokens", "brain eyes songs", env="HF_TOKEN", prefer=OPEN, about="Also gives more studio songs a day"),
    _p("ollama-cloud", "Ollama Cloud", "free", "https://ollama.com/v1", "https://ollama.com/settings/keys", "brain eyes", prefer=OPEN),
    # ── makers of their own models ──
    _p("moonshot", "Moonshot Kimi", "paid", "https://api.moonshot.ai/v1", "https://platform.moonshot.ai/console/api-keys", "brain eyes", prefer=[r"^kimi-k[\d.]+$", "^kimi"]),
    _p("zai", "Z.ai (GLM)", "free", "https://api.z.ai/api/paas/v4", "https://z.ai/manage-apikey/apikey-list", "brain eyes", prefer=[r"^glm-[\d.]+-flash", r"^glm-[\d.]+$", "^glm"]),
    _p("qwen", "Alibaba Qwen", "paid", "https://dashscope-intl.aliyuncs.com/compatible-mode/v1", "https://modelstudio.console.alibabacloud.com/?tab=api#/api-key", "brain eyes", env="DASHSCOPE_API_KEY", prefer=[r"^qwen[\d.]*-plus", r"^qwen[\d.]*-max", "^qwen"]),
    _p("minimax", "MiniMax", "paid", "https://api.minimax.io/v1", "https://platform.minimax.io/user-center/basic-information/interface-key", "brain", prefer=[r"^minimax-m[\d.]+$", "^minimax-m"], model="MiniMax-M2.5"),
    _p("stepfun", "StepFun", "paid", "https://api.stepfun.ai/v1", "https://platform.stepfun.ai", "brain eyes", prefer=["^step-[3-9]", "^step"]),
    _p("meta", "Meta Llama API", "paid", "https://api.llama.com/compat/v1", "https://llama.developer.meta.com", "brain eyes", env="LLAMA_API_KEY", prefer=["llama-4", "llama"]),
    _p("ai21", "AI21 Jamba", "paid", "https://api.ai21.com/studio/v1", "https://studio.ai21.com/account/api-key", "brain", prefer=["jamba-large", "jamba"], model="jamba-large"),
    _p("reka", "Reka", "paid", "https://api.reka.ai/v1", "https://platform.reka.ai", "brain eyes", prefer=["reka-flash", "reka"]),
    _p("inception", "Inception Mercury", "paid", "https://api.inceptionlabs.ai/v1", "https://platform.inceptionlabs.ai", "brain", prefer=[r"^mercury-\d", "mercury"]),
    _p("upstage", "Upstage Solar", "paid", "https://api.upstage.ai/v1", "https://console.upstage.ai/api-keys", "brain", prefer=["solar-pro", "solar"]),
    _p("writer", "Writer Palmyra", "paid", "https://api.writer.com/v1", "https://app.writer.com/aistudio", "brain", prefer=["palmyra-x5", "palmyra-x"]),
    _p("sarvam", "Sarvam", "paid", "https://api.sarvam.ai/v1", "https://dashboard.sarvam.ai", "brain", model="sarvam-105b", prefer=["sarvam"]),
    _p("xiaomi", "Xiaomi MiMo", "paid", "https://api.xiaomimimo.com/v1", "https://platform.xiaomimimo.com", "brain", prefer=[r"^mimo-v[\d.]+-pro", "^mimo"]),
    _p("tencent", "Tencent Hunyuan", "paid", "https://api.hunyuan.cloud.tencent.com/v1", "https://console.cloud.tencent.com/hunyuan/api-key", "brain", env="HUNYUAN_API_KEY", model="hunyuan-turbos-latest", prefer=["hunyuan"]),
    _p("baidu", "Baidu Qianfan (ERNIE)", "paid", "https://qianfan.baidubce.com/v2", "https://console.bce.baidu.com/iam/#/iam/apikey/list", "brain", env="QIANFAN_API_KEY", prefer=["ernie-[5-9]", "ernie-4.5", "ernie"]),
    _p("byteplus", "BytePlus (ByteDance Seed)", "paid", "https://ark.ap-southeast.bytepluses.com/api/v3", "https://console.byteplus.com/ark", "brain eyes", env="ARK_API_KEY", prefer=["seed-[2-9]", "seed", *OPEN]),
    # ── houses with many makers' models ──
    _p("together", "Together AI", "paid", "https://api.together.xyz/v1", "https://api.together.ai/settings/api-keys", "brain eyes ears voice", prefer=OPEN, hear={"models": ["openai/whisper-large-v3"]}, speak={"models": ["hexgrad/Kokoro-82M"], "voices": _KOKORO}),
    _p("fireworks", "Fireworks AI", "paid", "https://api.fireworks.ai/inference/v1", "https://app.fireworks.ai/settings/users/api-keys", "brain eyes ears", prefer=OPEN, hear={"models": ["whisper-v3"], "base_url": "https://audio-prod.api.fireworks.ai/v1"}),
    _p("deepinfra", "DeepInfra", "paid", "https://api.deepinfra.com/v1/openai", "https://deepinfra.com/dash/api_keys", "brain eyes ears voice", prefer=OPEN, hear={"models": ["openai/whisper-large-v3"]}, speak={"models": ["hexgrad/Kokoro-82M"], "voices": _KOKORO}),
    _p("vercel", "Vercel AI Gateway", "paid", "https://ai-gateway.vercel.sh/v1", "https://vercel.com/ai-gateway", "brain eyes", env="AI_GATEWAY_API_KEY", prefer=CLOSED),
    _p("requesty", "Requesty", "paid", "https://router.requesty.ai/v1", "https://app.requesty.ai/api-keys", "brain eyes", prefer=CLOSED),
    _p("poe", "Poe", "paid", "https://api.poe.com/v1", "https://poe.com/api_key", "brain eyes", prefer=CLOSED),
    _p("nebius", "Nebius Token Factory", "paid", "https://api.tokenfactory.nebius.com/v1", "https://tokenfactory.nebius.com", "brain eyes", prefer=OPEN),
    _p("novita", "Novita AI", "paid", "https://api.novita.ai/openai/v1", "https://novita.ai/settings/key-management", "brain eyes", prefer=OPEN),
    _p("siliconflow", "SiliconFlow", "paid", "https://api.siliconflow.com/v1", "https://cloud.siliconflow.com/account/ak", "brain eyes", prefer=OPEN),
    _p("baseten", "Baseten", "paid", "https://inference.baseten.co/v1", "https://app.baseten.co/settings/api_keys", "brain eyes", prefer=OPEN),
    _p("scaleway", "Scaleway (Europe)", "paid", "https://api.scaleway.ai/v1", "https://console.scaleway.com/iam/api-keys", "brain eyes ears", prefer=OPEN, hear={"models": ["whisper-large-v3"]}),
    _p("ovh", "OVHcloud AI Endpoints (Europe)", "paid", "https://oai.endpoints.kepler.ai.cloud.ovh.net/v1", "https://endpoints.ai.cloud.ovh.net", "brain eyes ears", prefer=OPEN, hear={"models": ["whisper-large-v3"]}),
    _p("chutes", "Chutes", "paid", "https://llm.chutes.ai/v1", "https://chutes.ai/app/api", "brain eyes", prefer=OPEN),
    _p("venice", "Venice AI", "paid", "https://api.venice.ai/api/v1", "https://venice.ai/settings/api", "brain eyes voice", prefer=CLOSED, speak={"models": ["tts-kokoro"], "voices": _KOKORO}),
    _p("parasail", "Parasail", "paid", "https://api.parasail.io/v1", "https://www.saas.parasail.io/keys", "brain eyes", prefer=OPEN),
    _p("nous", "Nous Research", "paid", "https://inference-api.nousresearch.com/v1", "https://portal.nousresearch.com", "brain", prefer=["hermes-4-405b", "hermes-4", "hermes", *CLOSED]),
    _p("featherless", "Featherless", "paid", "https://api.featherless.ai/v1", "https://featherless.ai/account/api-keys", "brain", prefer=OPEN),
    _p("friendli", "FriendliAI", "paid", "https://api.friendli.ai/serverless/v1", "https://friendli.ai/suite", "brain", env="FRIENDLI_TOKEN", prefer=OPEN),
    _p("inferencenet", "Inference.net", "paid", "https://api.inference.net/v1", "https://inference.net/dashboard", "brain", prefer=OPEN),
    _p("ionet", "io.net Intelligence", "paid", "https://api.intelligence.io.solutions/api/v1", "https://ai.io.net/ai/api-keys", "brain eyes", prefer=OPEN),
    _p("aimlapi", "AI/ML API", "paid", "https://api.aimlapi.com/v1", "https://aimlapi.com/app/keys", "brain eyes", prefer=CLOSED),
    _p("nanogpt", "NanoGPT", "paid", "https://nano-gpt.com/api/v1", "https://nano-gpt.com/api", "brain eyes", prefer=CLOSED),
    _p("digitalocean", "DigitalOcean Gradient", "paid", "https://inference.do-ai.run/v1", "https://cloud.digitalocean.com/gen-ai", "brain", prefer=CLOSED),
    _p("wandb", "Weights & Biases Inference", "paid", "https://api.inference.wandb.ai/v1", "https://wandb.ai/authorize", "brain", prefer=OPEN),
    _p("gmi", "GMI Cloud", "paid", "https://api.gmi-serving.com/v1", "https://console.gmicloud.ai", "brain eyes", prefer=OPEN),
    _p("cometapi", "CometAPI", "paid", "https://api.cometapi.com/v1", "https://api.cometapi.com/console/token", "brain eyes", prefer=CLOSED),
    # ── your own corner of a cloud: the address holds your account's name ──
    _p("azure", "Microsoft Azure OpenAI", "paid", "", "https://ai.azure.com", "brain eyes", env="AZURE_OPENAI_API_KEY", ask="https://YOUR-RESOURCE.openai.azure.com/openai/v1/", needs_model="the name of your deployment"),
    _p("bedrock", "Amazon Bedrock", "paid", "", "https://console.aws.amazon.com/bedrock", "brain eyes", env="BEDROCK_API_KEY", ask="https://bedrock-mantle.us-east-1.api.aws/v1", prefer=CLOSED),
    _p("cloudflare", "Cloudflare Workers AI", "free", "", "https://dash.cloudflare.com/profile/api-tokens", "brain eyes", env="CLOUDFLARE_AI_TOKEN", ask="https://api.cloudflare.com/client/v4/accounts/YOUR-ACCOUNT-ID/ai/v1", model="@cf/openai/gpt-oss-120b", prefer=OPEN),
    _p("lmstudio", "LM Studio (on this computer)", "free", "http://localhost:1234/v1", "https://lmstudio.ai", "brain eyes", env="LMSTUDIO_API_KEY", nokey=True, prefer=OPEN, about="No key: start its server first"),
    _p("custom", "Any other service", "paid", "", "", "brain eyes", env="OWN_API_KEY", ask="https://.../v1", prefer=CLOSED, about="Every service that speaks the OpenAI way"),
    # ── voices and ears only ──
    _p("elevenlabs", "ElevenLabs", "free", "https://api.elevenlabs.io", "https://elevenlabs.io/app/settings/api-keys", "voice ears", hear={"kind": "elevenlabs"}, speak={"kind": "elevenlabs"}, about="Very human voices"),
    _p("deepgram", "Deepgram", "free", "https://api.deepgram.com", "https://console.deepgram.com", "ears voice", hear={"kind": "deepgram"}, speak={"kind": "deepgram"}),
    _p("fish", "Fish Audio", "free", "https://api.fish.audio", "https://fish.audio/app/api-keys/", "voice", speak={"kind": "fish"}, about="A human voice (a man's)"),
    _p("cartesia", "Cartesia", "free", "https://api.cartesia.ai", "https://play.cartesia.ai/keys", "voice", speak={"kind": "cartesia"}),
    _p("assemblyai", "AssemblyAI", "free", "https://api.assemblyai.com", "https://www.assemblyai.com/app/api-keys", "ears", hear={"kind": "assemblyai"}),
]
BY_ID = {p["id"]: p for p in ALL}
SPOKEN_OF = {"brain": "Brain", "eyes": "Eyes", "ears": "Ears", "voice": "Voice", "live": "Live mode", "songs": "Songs"}


def for_page() -> list[dict]:
    keep = ("id", "name", "cost", "url", "gives", "about", "ask", "payable", "nokey", "needs_model")
    return [{k: p[k] for k in keep if p.get(k)} for p in ALL]


def entry(p: dict, base_url: str = "", model: str = "", pay: bool = False) -> dict:
    """A service as config.yaml would describe it."""
    base = (str(base_url or "").strip() or p["base_url"]).rstrip("/") + ("/" if p["base_url"].endswith("/") else "")
    return {"name": f"own-{p['id']}", "provider": p["id"], "base_url": base, "api_key_env": p["env"], "paid": bool(pay or p["cost"] == "paid"), "model": str(model or "").strip() or "auto",
            "prefer": p.get("prefer") or [], "avoid": NOT_CHAT, "vision": "auto" if "eyes" in p["gives"] else False, "timeout": 90, "max_prompt_tokens": 100000, "max_output_tokens": 8192}


def eyes_entry(p: dict, base_url: str = "", pay: bool = False) -> dict:
    """When the model it thinks with can't see, another model of the same service does: it is only used for looking."""
    e = entry(p, base_url, "", pay)
    return {**e, "name": e["name"] + "-eyes", "only_seeing": True, "vision": True, "roles": {r: 0 for r in ("planner", "executor", "coder", "verifier", "fast")}}
