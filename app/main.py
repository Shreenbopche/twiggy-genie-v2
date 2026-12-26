from contextlib import asynccontextmanager
from pathlib import Path
from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, FileResponse
from fastapi.middleware.cors import CORSMiddleware

load_dotenv()

from app.database import init_db
from app.api.eval import router as eval_router
from app.api.auth import router as auth_router
from app.api.chat import router as chat_router
from mcp.server.transport_security import TransportSecuritySettings
from app.mcp_server.server import mcp
from app.core.auth import resolve_user_from_token, current_user_var

mcp_app = mcp.streamable_http_app(stateless_http=True, transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))

@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    async with mcp.session_manager.run():
        yield

app = FastAPI(title="Twiggy Genie API & MCP Server", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
    expose_headers=["Mcp-Session-Id"],
)

@app.middleware("http")
async def mcp_bearer_auth_middleware(request: Request, call_next):
    if request.url.path.startswith("/mcp"):
        auth_header = request.headers.get("Authorization", "")
        if not auth_header.startswith("Bearer "):
            return JSONResponse(
                status_code=401,
                content={"error": "Missing or invalid Authorization: Bearer <token> header"},
            )
        raw_token = auth_header.removeprefix("Bearer ").strip()
        user = await resolve_user_from_token(raw_token)
        if not user:
            return JSONResponse(status_code=401, content={"error": "Invalid or expired Bearer token"})

        reset_token = current_user_var.set(user)
        try:
            return await call_next(request)
        finally:
            current_user_var.reset(reset_token)

    return await call_next(request)

@app.get("/")
async def index():
    return FileResponse(Path(__file__).resolve().parent.parent / "static" / "index.html")

@app.get("/health")
async def health():
    return {"status": "ok"}

app.include_router(eval_router)
app.include_router(auth_router)
app.include_router(chat_router)
app.mount("/", mcp_app)

