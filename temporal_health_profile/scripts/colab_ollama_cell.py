# Agent2Action: a 12B model on a free Colab GPU, reachable from your laptop (ADR P2-013, VibeCoded PR-005).
#
# Paste this whole file into ONE Colab cell. First: Runtime > Change runtime type > T4 GPU. Keep the tab open.
# It installs Ollama + cloudflared, pulls gemma4:12b (fallback gemma3:12b), checks that the model returns
# schema-valid JSON, opens a Cloudflare quick tunnel (no account) and prints the line for temporal_health_profile/.env:
#     OLLAMA_API_BASE=https://<random>.trycloudflare.com
# Then on the laptop: A2A_LLM_PROFILE=colab ... (config/models.yaml `colab`). Nothing runs locally.
# The tunnel URL is public and has no password: synthetic / public data only, and don't share it.
import json, os, re, subprocess, time, urllib.request

CANDIDATES = ["gemma4:12b", "gemma3:12b"]   # first one that passes the JSON check is used; both are in the profile
CTX = 16384                                  # must match num_ctx in the `colab` profile (no model reload per call)


def sh(cmd):
    print("$", cmd)
    subprocess.run(cmd, shell=True, check=True)


def get(url, timeout=5):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.load(r)


def post(url, body, timeout=600):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


if subprocess.run("nvidia-smi", shell=True, capture_output=True).returncode != 0:
    raise SystemExit("No GPU attached. Runtime > Change runtime type > T4 GPU, then rerun this cell.")
print(subprocess.run("nvidia-smi --query-gpu=name,memory.total --format=csv,noheader", shell=True,
                     capture_output=True, text=True).stdout.strip())

# 1. install Ollama (>= 0.30.9 for gemma4) and cloudflared
sh("apt-get -qq update > /dev/null && apt-get -qq install -y pciutils lshw zstd > /dev/null")
sh("curl -fsSL https://ollama.com/install.sh | sh > /dev/null")
sh("ollama --version || true")
sh("wget -q -O /usr/local/bin/cloudflared "
   "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 "
   "&& chmod +x /usr/local/bin/cloudflared")

# 2. start the server: 2 parallel requests (= max_concurrency of the `colab` profile), 16k context, flash attention
#    + q8 KV cache to fit a T4
env = dict(os.environ, OLLAMA_HOST="127.0.0.1:11434", OLLAMA_NUM_PARALLEL="2", OLLAMA_KEEP_ALIVE="-1",
           OLLAMA_CONTEXT_LENGTH=str(CTX), OLLAMA_FLASH_ATTENTION="1", OLLAMA_KV_CACHE_TYPE="q8_0",
           OLLAMA_MAX_LOADED_MODELS="1")
subprocess.Popen(["ollama", "serve"], env=env, stdout=open("/content/ollama.log", "w"), stderr=subprocess.STDOUT)
for _ in range(60):
    try:
        get("http://127.0.0.1:11434/api/tags")
        break
    except Exception:
        time.sleep(1)
else:
    raise RuntimeError("ollama serve did not start; see /content/ollama.log")

# 3. pull a model and check it returns schema-valid JSON (the pipeline sends a JSON schema on every call)
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["draft_nonce", "actions"],
          "properties": {"draft_nonce": {"type": "string"}, "actions": {"type": "array", "items": {
              "type": "object", "additionalProperties": False, "required": ["action_type", "target", "retest_days"],
              "properties": {"action_type": {"enum": ["repeat_test", "monitor", "no_action"]},
                             "target": {"type": "string"}, "retest_days": {"type": "integer"}}}}}}
chosen = None
for model in CANDIDATES:
    try:
        sh(f"ollama pull {model}")
        r = post("http://127.0.0.1:11434/api/chat", {
            "model": model, "stream": False, "format": SCHEMA, "options": {"num_ctx": CTX},
            "messages": [{"role": "system", "content": "You are one doctor on a panel. Synthetic data."},
                         {"role": "user", "content": "HbA1c 7.4 % (high) on 2025-06-10 [f1]. Allowed retest_days: "
                                                     "14, 30, 84, 90, 180. Propose up to two actions. "
                                                     "Echo draft_nonce = ab12cd34ef56"}]})
        out = json.loads(r["message"]["content"])
        ok = out.get("draft_nonce") == "ab12cd34ef56" and isinstance(out.get("actions"), list)
        tps = r.get("eval_count", 0) / max(r.get("eval_duration", 1) / 1e9, 1e-9)
        print(f"{model}: JSON check {'PASS' if ok else 'FAIL'}  {tps:.1f} tokens/s  -> {json.dumps(out)}")
        if ok:
            chosen = model
            break
    except Exception as ex:  # noqa: BLE001
        print(f"{model}: failed ({type(ex).__name__}: {ex}); trying the next candidate")
if chosen is None:
    raise RuntimeError("no candidate model passed the JSON check; see /content/ollama.log")
sh("ollama ps")   # PROCESSOR should say 100% GPU

# 4. open the tunnel and wait until the public URL answers
subprocess.Popen(["cloudflared", "tunnel", "--no-autoupdate", "--url", "http://127.0.0.1:11434",
                  "--http-host-header", "localhost:11434"],
                 stdout=open("/content/tunnel.log", "w"), stderr=subprocess.STDOUT)
url = None
for _ in range(60):
    m = re.search(r"https://[-a-z0-9]+\.trycloudflare\.com", open("/content/tunnel.log").read())
    if m:
        url = m.group(0)
        break
    time.sleep(1)
if not url:
    raise RuntimeError("no tunnel URL; see /content/tunnel.log")
for _ in range(30):   # DNS for a new quick tunnel can take a few seconds
    try:
        models = [x["name"] for x in get(f"{url}/api/tags", timeout=10)["models"]]
        break
    except Exception:
        time.sleep(3)
else:
    raise RuntimeError(f"tunnel {url} not reachable yet; check /content/tunnel.log")

print("\n" + "=" * 72)
print(f"Model in use: {chosen}   (models on the server: {models})")
print("Put this line in temporal_health_profile/.env on your laptop:\n")
print(f"OLLAMA_API_BASE={url}\n")
print("Then run with A2A_LLM_PROFILE=colab. Rerun this cell if Colab disconnects (the URL changes).")
print("=" * 72)
