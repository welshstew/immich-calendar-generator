# Local AI on your own NVIDIA GPU

Run the calendar on a laptop or PC with an NVIDIA graphics card and do the AI photo edits on that card. Nothing is sent to a cloud service, and there's no per-image cost.

It runs two containers:

| Container | What it does |
| --- | --- |
| `sd-server` | [stable-diffusion.cpp](https://github.com/leejet/stable-diffusion.cpp)'s server, built for your card, running [Qwen-Image-Edit-2511](https://huggingface.co/unsloth/Qwen-Image-Edit-2511-GGUF) (Apache 2.0). It speaks the OpenAI image-edit API. |
| `immich-family-calendar` | The calendar app, with the **Local server** AI provider switched on and pointed at `sd-server` (`LOCAL_AI_URL`). |

## Needs

- An NVIDIA card with **16 GB or more** of video memory (an RTX 5090 Laptop GPU has 24 GB), a recent driver, and about 25 GB of RAM to spare: `--offload-to-cpu` keeps the parts not in use in RAM.
- Podman (or Docker) with the **NVIDIA Container Toolkit** and a CDI spec:
  ```sh
  sudo dnf install nvidia-container-toolkit        # Fedora; apt on Debian/Ubuntu
  sudo nvidia-ctk cdi generate --output=/etc/cdi/nvidia.yaml
  ```
- About 40 GB of disk: 23 GB of models plus the build image.

## Set up and start

```sh
./deploy/local-gpu/setup.sh
podman compose -f deploy/local-gpu/compose.yml up -d
```

`setup.sh` pulls the CUDA base images by their full names (Podman won't guess a registry for the short names in sd-server's Dockerfile when run without a terminal), builds `sd-server` with CUDA 12.8 for your card's architecture (`sm_120` on RTX 50-series), which takes 15-30 minutes the first time, then downloads the model. It's safe to run again: finished steps are skipped and interrupted downloads resume.

Open <http://localhost:8080>, enter your Immich details in **Settings**, and click **Test** on **Local server** under *AI image providers*. `sd-server`'s own web UI is at <http://localhost:1234> if you want to try prompts directly.

`sd-server` only answers requests addressed to an IP, `localhost` or an origin in `--cors-origins`, so the compose file allows `http://sd-server:1234`, the address the calendar uses. Other web origins are still refused.

## Choices

| Variable | Default | Meaning |
| --- | --- | --- |
| `QWEN_QUANT` | `Q4_K_M` (12.8 GB) | `Q5_K_M` (15.4 GB) or `Q8_0` (22.4 GB) for better detail on larger cards. Set it for both `setup.sh` and `compose`. |
| `MODELS_DIR` | `deploy/local-gpu/models` | Where the models are kept. |
| `CUDA_VERSION` | `12.8.1` | CUDA used for the build. RTX 50-series cards need 12.8 or later. |
| `PUID` / `PGID` | `1000` | File owner for `config/` and `output/` (your user on most Linux desktops). |

## Speed and limits

- On an RTX 5090 Laptop GPU (24 GB) with the default `Q4_K_M` model, one 1024 px edit takes about 140 seconds (20 steps), using about 14 GB of video memory. Slower cards and larger quantisations take longer; try one photo before a whole set. The app allows up to 15 minutes per photo for local servers and sends 1024 px photos to keep memory use down.
- Open models don't refuse requests the way cloud services do, but the [AI guide](../../docs/ai-guide.md)'s advice on characters and real people still applies to what you print and share.

## Test it

With `sd-server` running, the GPU tests make real edits (original rock-star characters added backstage behind a couple from the test family), once directly and once through the whole app, and save a before/after picture of each for you to check the faces:

```sh
LOCAL_AI_URL=http://127.0.0.1:1234 GPU_TEST_OUT=gpu-test-output python -m pytest -v tests/test_local_gpu.py
```

They take about four minutes on an RTX 5090 Laptop GPU and are skipped when `LOCAL_AI_URL` isn't set, so CI doesn't run them.
