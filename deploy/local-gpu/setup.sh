#!/usr/bin/env bash
# One-off setup for running AI enhancements on this machine's NVIDIA GPU.
#
#   1. Builds stable-diffusion.cpp's sd-server for your card (CUDA, your GPU's architecture).
#   2. Downloads Qwen-Image-Edit-2511 (Apache 2.0) and its text encoder and VAE (~23 GB).
#
# Then: podman compose -f deploy/local-gpu/compose.yml up -d
#
# Environment overrides:
#   MODELS_DIR   where models go (default: deploy/local-gpu/models)
#   QWEN_QUANT   Q4_K_M (12.8 GB, default), Q5_K_M (15.4 GB) or Q8_0 (22.4 GB)
#   CUDA_VERSION CUDA toolkit to build with (default 12.8.1; 12.8+ is needed for RTX 50xx)
#   SKIP_BUILD=1 / SKIP_MODELS=1 to do only one half
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
SDCPP_SHA=5544c543ec666e061c31c49b03f911496ba8e154   # stable-diffusion.cpp master, 2026-12-01
SDCPP_REF=${SDCPP_SHA:0:12}
MODELS_DIR=${MODELS_DIR:-$here/models}
QWEN_QUANT=${QWEN_QUANT:-Q4_K_M}
CUDA_VERSION=${CUDA_VERSION:-12.8.1}
SRC=${SDCPP_SRC:-${XDG_CACHE_HOME:-$HOME/.cache}/immich-calendar/stable-diffusion.cpp}
ENGINE=${ENGINE:-$(command -v podman || command -v docker || true)}

say() { printf '\n\033[1m%s\033[0m\n' "$*"; }
die() { printf 'Error: %s\n' "$*" >&2; exit 1; }

[ -n "$ENGINE" ] || die "Install podman (or docker) first."
command -v nvidia-smi >/dev/null || die "nvidia-smi not found: install the NVIDIA driver first."

gpu=$(nvidia-smi --query-gpu=name,memory.total,compute_cap --format=csv,noheader | head -1)
cap=$(echo "$gpu" | awk -F', ' '{print $3}')
arch=${CUDA_ARCHITECTURES:-${cap/./}}
say "GPU: $gpu  (building for sm_$arch)"

if [ "$(basename "$ENGINE")" = podman ]; then
  if ! nvidia-ctk cdi list 2>/dev/null | grep -q 'nvidia.com/gpu=all'; then
    die "No CDI spec for the GPU. Install nvidia-container-toolkit, then run:
  sudo nvidia-ctk cdi generate --output=/etc/cdi/nvidia.yaml"
  fi
fi

# ----------------------------------------------------------------------------- sd-server
if [ "${SKIP_BUILD:-}" != 1 ]; then
  if "$ENGINE" image exists "localhost/sd-server-cuda:$SDCPP_REF" 2>/dev/null; then
    say "sd-server image localhost/sd-server-cuda:$SDCPP_REF already built."
  else
    say "Fetching stable-diffusion.cpp @ $SDCPP_REF into $SRC"
    if [ ! -d "$SRC/.git" ]; then
      mkdir -p "$(dirname "$SRC")"
      git clone --filter=blob:none https://github.com/leejet/stable-diffusion.cpp "$SRC"
    fi
    git -C "$SRC" fetch --quiet origin "$SDCPP_SHA"
    git -C "$SRC" checkout --quiet "$SDCPP_SHA"
    git -C "$SRC" submodule update --init --recursive --quiet
    # The Dockerfile uses short image names (nvidia/cuda:...). Podman won't guess a registry
    # without a terminal, so pull the base images by their full names first; the build then
    # finds them locally.
    for stage in devel runtime; do
      "$ENGINE" pull "docker.io/nvidia/cuda:${CUDA_VERSION}-${stage}-ubuntu24.04"
    done
    say "Building sd-server with CUDA $CUDA_VERSION (15-30 minutes the first time)"
    "$ENGINE" build -f "$SRC/docker/Dockerfile.cuda" \
      --build-arg "CUDA_VERSION=$CUDA_VERSION" \
      --build-arg "CUDA_ARCHITECTURES=$arch" \
      -t "localhost/sd-server-cuda:$SDCPP_REF" "$SRC"
  fi
fi

# ----------------------------------------------------------------------------- models
fetch() {  # fetch <hf repo> <path in repo> <dest dir>
  local url="https://huggingface.co/$1/resolve/main/$2" out="$3/$(basename "$2")"
  mkdir -p "$3"
  if [ -s "$out" ] && [ ! -e "$out.part" ]; then
    echo "  have $(basename "$out")"
    return
  fi
  echo "  downloading $(basename "$out")"
  touch "$out.part"
  curl -fL --retry 5 -C - -o "$out" "$url"
  rm -f "$out.part"
}

if [ "${SKIP_MODELS:-}" != 1 ]; then
  say "Downloading models into $MODELS_DIR"
  fetch unsloth/Qwen-Image-Edit-2511-GGUF "qwen-image-edit-2511-$QWEN_QUANT.gguf" "$MODELS_DIR/diffusion_models"
  fetch mradermacher/Qwen2.5-VL-7B-Instruct-GGUF Qwen2.5-VL-7B-Instruct.Q8_0.gguf "$MODELS_DIR/text_encoders"
  fetch mradermacher/Qwen2.5-VL-7B-Instruct-GGUF Qwen2.5-VL-7B-Instruct.mmproj-Q8_0.gguf "$MODELS_DIR/text_encoders"
  fetch Comfy-Org/Qwen-Image_ComfyUI split_files/vae/qwen_image_vae.safetensors "$MODELS_DIR/vae"
fi

mkdir -p "$here/../../config" "$here/../../output"
say "Done. Start it with:"
echo "  SDCPP_REF=$SDCPP_REF QWEN_QUANT=$QWEN_QUANT MODELS_DIR=$MODELS_DIR \\"
echo "    podman compose -f deploy/local-gpu/compose.yml up -d"
echo "Then open http://localhost:8080 (sd-server's own UI: http://localhost:1234)."
