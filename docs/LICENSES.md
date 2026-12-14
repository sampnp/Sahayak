# Licences

Sahayak's own code is under the **MIT licence** (see [LICENSE](../LICENSE)): anyone may use, change and share it,
including commercially, as long as they keep the copyright notice. This page lists what the models and libraries it
uses allow. It is a summary for the project, not legal advice; each project's own licence is what counts.

Checked on 14 Dec 2026: models from their official model cards, packages from the licence information inside each
installed package (and, where that was empty, its licence file or project page). How to re-check is at the end.

## Models

| Model | Used for | Where it runs | Licence |
|---|---|---|---|
| `openai/gpt-oss-120b` | Interviewer and judge | Groq API (free tier) | Apache-2.0 |
| `openai/gpt-oss-20b` | Simulated candidates in the evals | Groq API (free tier) | Apache-2.0 |
| `whisper-large-v3-turbo` | Speech-to-text | Groq API (free tier) | MIT |
| Kokoro-82M (`kokoro-v1.0.onnx`) | Text-to-speech | Locally, on the CPU | Apache-2.0 |
| BAAI `bge-small-en-v1.5` (Qdrant's ONNX version) | Embeddings for JD/FAQ search | Locally | MIT |
| Silero VAD (inside Pipecat) | Detecting speech and silence | Locally | MIT |
| Smart Turn v3.2 (inside Pipecat) | Deciding when the candidate has finished speaking (D73) | Locally | BSD-2-Clause (ships in the `pipecat-ai` package) |

The Groq models are used through Groq's API, so Groq's terms of service apply to that use as well.

## What needs attention

Almost every package is under a permissive licence (MIT, BSD, Apache-2.0, ISC, PSF, Unlicense), which allows
any use as long as the notices are kept. The exceptions:

- **GPL-3.0: `phonemizer` and espeak-ng** (bundled by `espeakng-loader`). Kokoro uses them to turn text into
  sounds, so they are only part of the voice feature. Using them, and publishing Sahayak's own code under MIT,
  is fine. But anyone who **distributes a bundled product** that includes them (for example a Docker image with
  voice, or an installer) must follow GPL-3.0 for that product, which mainly means sharing its source code. A
  company that wants to avoid that would replace the text-to-speech part.
- **LGPL: `psycopg` (PostgreSQL driver) and `num2words`.** LGPL allows using a library from any program, as long
  as the library itself can be replaced. That is the normal case for Python packages, so nothing to do.
- **MPL-2.0: `certifi`** (the list of trusted certificates) and part of **`tqdm`**. MPL only applies to changes
  made to those files themselves, so nothing to do.

## Every package in requirements.lock

| Package | Version | Licence |
|---|---|---|
| aiofiles | 25.1.0 | Apache Software License |
| aiohappyeyeballs | 2.7.1 | Python Software Foundation License |
| aiohttp | 3.14.5 | Apache-2.0 AND MIT |
| aioice | 0.15.1 | BSD-3-Clause |
| aiortc | 1.17.2 | BSD-3-Clause |
| aiosignal | 1.4.0 | Apache Software License |
| alembic | 1.20.1 | MIT |
| altair | 6.4.0 | BSD-3-Clause |
| annotated-doc | 0.0.7 | MIT |
| annotated-types | 0.8.0 | MIT |
| anyio | 4.16.0 | MIT |
| attrs | 26.1.0 | MIT |
| av | 19.0.2 | BSD-3-Clause |
| backoff | 2.2.1 | MIT License |
| bcrypt | 5.1.0 | Apache-2.0 |
| certifi | 2026.11.20 | Mozilla Public License 2.0 (MPL 2.0) |
| cffi | 2.1.1 | MIT-0 |
| charset-normalizer | 3.5.3 | MIT |
| click | 8.5.1 | BSD-3-Clause |
| cloudpickle | 3.1.3 | BSD-3-Clause |
| colorama | 0.4.6 | BSD License |
| cryptography | 51.0.1 | Apache-2.0 OR BSD-3-Clause |
| distro | 1.9.0 | Apache Software License |
| dlinfo | 2.0.0 | MIT |
| dnspython | 2.9.2 | ISC |
| docopt | 0.6.2 | MIT License |
| docstring-parser | 0.18.0 | MIT License |
| email-validator | 2.4.0 | The Unlicense (Unlicense) |
| espeakng-loader | 0.2.4 | MIT (project page); bundles espeak-ng, which is GPL-3.0 |
| fastapi | 0.165.2 | MIT |
| fastembed | 0.9.1 | Apache-2.0 |
| filelock | 4.3.3 | MIT |
| flatbuffers | 25.12.19 | Apache Software License |
| frozenlist | 1.8.0 | Apache-2.0 |
| fsspec | 2026.9.0 | BSD-3-Clause |
| google-crc32c | 1.9.1 | Apache-2.0 |
| googleapis-common-protos | 1.76.0 | Apache-2.0 |
| groq | 1.7.0 | Apache Software License |
| h11 | 0.16.0 | MIT License |
| hf-xet | 1.8.0 | Apache-2.0 |
| httpcore | 1.0.9 | BSD-3-Clause |
| httpcore2 | 2.18.1 | BSD-3-Clause |
| httptools | 0.9.0 | MIT |
| httpx | 0.29.0 | BSD-3-Clause |
| httpx2 | 2.18.1 | BSD-3-Clause |
| httpx2-jsfetch | 1.0 | BSD-3-Clause (PyPI; only in browsers, never installed here) |
| huggingface-hub | 1.33.0 | Apache Software License |
| idna | 3.21 | BSD-3-Clause |
| ifaddr | 0.2.0 | MIT License |
| iniconfig | 2.3.1 | MIT |
| itsdangerous | 2.2.0 | BSD License |
| jinja2 | 3.1.6 | BSD License |
| jiter | 0.19.0 | MIT |
| joblib | 1.6.0 | BSD-3-Clause |
| jsonschema | 4.26.0 | MIT |
| jsonschema-specifications | 2025.9.1 | MIT |
| kokoro-onnx | 0.6.1 | MIT (licence file in the package) |
| langfuse | 5.3.0 | MIT |
| loguru | 0.7.3 | MIT License |
| loudness | 0.2.0 | MIT |
| mako | 1.4.3 | MIT |
| markdown | 3.11.4 | BSD-3-Clause |
| markupsafe | 3.0.4 | BSD-3-Clause |
| mmh3 | 5.3.2 | MIT License |
| multidict | 7.2.1 | Apache-2.0 |
| narwhals | 2.30.0 | MIT |
| num2words | 0.5.14 | GNU Library or Lesser General Public License (LGPL) |
| numpy | 2.5.5 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 |
| onnxruntime | 1.32.0 | MIT License |
| openai | 3.65.0 | Apache-2.0 |
| opencv-python-headless | 4.14.0.94 | Apache Software License |
| opentelemetry-api | 1.46.1 | Apache-2.0 |
| opentelemetry-exporter-http-transport | 0.67b1 | Apache-2.0 |
| opentelemetry-exporter-otlp-common | 0.67b1 | Apache-2.0 |
| opentelemetry-exporter-otlp-proto-common | 1.46.1 | Apache-2.0 |
| opentelemetry-exporter-otlp-proto-http | 1.46.1 | Apache-2.0 |
| opentelemetry-proto | 1.46.1 | Apache-2.0 |
| opentelemetry-sdk | 1.46.1 | Apache-2.0 |
| opentelemetry-semantic-conventions | 0.67b1 | Apache-2.0 |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause |
| pandas | 3.1.2 | BSD-3-Clause |
| phonemizer | 3.6.0 | GNU General Public License v3 or later (GPLv3+) |
| pillow | 13.0.0 | MIT-CMU |
| pipecat-ai | 1.18.0 | BSD-2-Clause |
| pipecat-resampler | 0.2.0 | BSD-2-Clause |
| pluggy | 1.7.0 | MIT License |
| propcache | 0.5.4 | Apache-2.0 |
| protobuf | 6.33.6 | 3-Clause BSD License |
| psycopg | 3.3.9 | LGPL-3.0-only |
| psycopg-binary | 3.3.9 | LGPL-3.0-only |
| py-rust-stemmers | 0.1.8 | MIT (licence file in the package) |
| pyarrow | 26.0.1 | Apache-2.0 |
| pycparser | 3.12 | BSD-3-Clause |
| pydantic | 2.14.4 | MIT |
| pydantic-core | 2.50.5 | MIT |
| pydantic-settings | 2.16.4 | MIT |
| pydeck | 0.9.3 | Apache License 2.0 |
| pyee | 16.1.0 | MIT License |
| pygments | 2.21.0 | BSD-2-Clause |
| pyjwt | 2.15.1 | MIT |
| pylibsrtp | 1.1.0 | BSD-3-Clause |
| pyopenssl | 26.5.1 | Apache-2.0 |
| pytest | 9.2.0 | MIT |
| python-dateutil | 4.0.0 | BSD-3-Clause |
| python-dotenv | 1.2.4 | BSD-3-Clause |
| python-multipart | 0.0.34 | Apache-2.0 |
| pyyaml | 6.0.4 | MIT License |
| referencing | 0.37.0 | MIT |
| requests | 2.34.2 | Apache Software License |
| rpds-py | 2026.9.1 | MIT |
| sentencex | 1.0.37 | MIT |
| sniffio | 1.3.1 | MIT License / Apache Software License |
| soundfile | 0.13.1 | BSD License |
| sqlalchemy | 2.1.10 | MIT |
| starlette | 1.10.0 | BSD-3-Clause |
| streamlit | 1.68.0 | Apache-2.0 |
| tokenizers | 0.23.3 | Apache Software License |
| tqdm | 4.70.1 | MPL-2.0 AND MIT |
| truststore | 0.10.5 | MIT |
| typing-extensions | 4.16.0 | PSF-2.0 |
| typing-inspection | 0.4.5 | MIT |
| tzdata | 2026.6 | Apache-2.0 |
| urllib3 | 2.8.0 | MIT |
| uvicorn | 0.56.0 | BSD-3-Clause |
| uvloop | 0.24.0 | MIT / Apache-2.0 (PyPI; Linux and macOS only) |
| watchdog | 7.1.1 | Apache-2.0 |
| watchfiles | 1.3.0 | MIT License |
| websockets | 17.4 | BSD-3-Clause |
| win32-setctime | 1.2.1 | MIT License |
| wrapt | 2.5.2 | BSD-2-Clause |
| yarl | 1.25.1 | Apache-2.0 |

## How to re-check

The table above was made from `requirements.lock`: for each package, the licence in its installed metadata
(`importlib.metadata`: `License-Expression`, else the `License ::` classifiers, else the `License` field).
After updating the lock file, check new packages the same way, or on their PyPI page.
