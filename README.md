# Sahayak

An AI agent that runs first-round candidate screening interviews (text and voice) and writes evidence-based reports for recruiters. The recruiter always makes the final decision.

> Work in progress. Full documentation arrives in Phase 8.

## Quick start (Windows, no Docker)

```powershell
cd C:\projects\sahayak
uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
copy .env.example .env      # then paste your Groq key into LLM_API_KEY and STT_API_KEY
.venv\Scripts\python -m scripts.check_llm
.venv\Scripts\python -m pytest
```
