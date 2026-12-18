#!/usr/bin/env bash
# CanaryLab Kaggle bootstrap script: installs Ollama (official Linux installer)
# and launches ollama serve on single GPU (CUDA_VISIBLE_DEVICES=0) with keep-alive.
set -euo pipefail

export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-0}"
export OLLAMA_HOST="${OLLAMA_HOST:-127.0.0.1:11434}"
export OLLAMA_KEEP_ALIVE="${OLLAMA_KEEP_ALIVE:-24h}"
export OLLAMA_MAX_LOADED_MODELS="${OLLAMA_MAX_LOADED_MODELS:-1}"

if ! command -v zstd >/dev/null 2>&1; then
  if command -v apt-get >/dev/null 2>&1; then
    apt-get update -qq && apt-get install -y -qq zstd pciutils >/dev/null 2>&1 || true
  fi
fi

if ! command -v ollama >/dev/null 2>&1; then
  echo "[bootstrap] Installing Ollama via official Linux script..."
  curl -fsSL https://ollama.com/install.sh | sh
else
  echo "[bootstrap] Ollama already installed: $(ollama --version)"
fi

if ! curl -fsS "http://127.0.0.1:11434/api/version" >/dev/null 2>&1; then
  echo "[bootstrap] Starting ollama serve (CUDA_VISIBLE_DEVICES=${CUDA_VISIBLE_DEVICES}, OLLAMA_KEEP_ALIVE=${OLLAMA_KEEP_ALIVE})..."
  nohup ollama serve >/tmp/ollama_serve.log 2>&1 &
  for i in $(seq 1 30); do
    if curl -fsS "http://127.0.0.1:11434/api/version" >/dev/null 2>&1; then
      echo "[bootstrap] Ollama ready: $(curl -fsS http://127.0.0.1:11434/api/version)"
      exit 0
    fi
    sleep 2
  done
  echo "[bootstrap] ERROR: Ollama server did not become ready in time."
  tail -n 50 /tmp/ollama_serve.log || true
  exit 1
fi

echo "[bootstrap] Ollama already running: $(curl -fsS http://127.0.0.1:11434/api/version)"
