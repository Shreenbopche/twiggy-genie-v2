# Twiggy Genie

AI-powered conversational food ordering agent built with FastAPI, FastMCP (Streamable HTTP), Pydantic AI V2, and Gemini.

## Quickstart
1. Activate venv: `.\.venv\Scripts\activate`
2. Install deps: `pip install -r requirements.txt`
3. Seed database: `python scripts/seed.py`
4. Run server: `uvicorn app.main:app --port 8000`
5. Open `http://127.0.0.1:8000`

## Automated Evals
With the server running on port 8000:
```powershell
$env:PYTHONPATH="."
python tests/run_evals.py
```
