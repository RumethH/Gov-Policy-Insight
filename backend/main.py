import json
import logging
import os
import re
import threading
from typing import Iterator, List, Optional

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from dotenv import load_dotenv
from pydantic import BaseModel, Field

# Load .env before anything reads config (passcode, session secret, limits); the RAG
# chain is imported lazily, so its own load_dotenv() would run too late for /api/auth.
load_dotenv()

from backend.core import auth  # noqa: E402
from backend.core.settings import is_production

logger = logging.getLogger("chatgpi")

MAX_PROMPT_CHARS = 1000
MAX_BODY_BYTES = 16 * 1024
GREETING = (
    "Hello, I'm chatGPI. Ask me about NSW Government policies, such as cyber security, "
    "risk management, legislative compliance, climate change or transport infrastructure "
    "planning, and I'll answer with page-level citations."
)
_UUID_PATTERN = r"^[0-9a-fA-F-]{32,36}$"
_API_KEY_PATTERN = re.compile(r"^[A-Za-z0-9_\-]{30,100}$")

app = FastAPI(
    title="ChatGPI Backend",
    docs_url=None if is_production() else "/api/docs",
    redoc_url=None,
    openapi_url=None if is_production() else "/api/openapi.json",
)
router = APIRouter(prefix="/api")

# The RAG chain loads spaCy, Presidio and FlashRank, so it's built on first use rather
# than at import: health checks and logins stay fast on a cold serverless start.
_chain = None
_chain_lock = threading.Lock()
_limiter = auth.build_rate_limiter()


def get_chain():
    global _chain
    if _chain is None:
        with _chain_lock:
            if _chain is None:
                from backend.core.chains import RAGChain
                _chain = RAGChain()
    return _chain


class ChatRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=MAX_PROMPT_CHARS)
    conversation_id: str = Field(pattern=_UUID_PATTERN)
    stream: bool = False


class ChatResponse(BaseModel):
    answer: str
    citations: List[dict]
    metadata: Optional[dict] = {}


class AuthRequest(BaseModel):
    passcode: str = Field(min_length=1, max_length=200)


@app.middleware("http")
async def limit_body_size(request: Request, call_next):
    length = request.headers.get("content-length")
    if length is not None and (not length.isdigit() or int(length) > MAX_BODY_BYTES):
        return JSONResponse(status_code=413, content={"detail": "Request too large."})
    return await call_next(request)


@app.exception_handler(Exception)
async def unhandled_error(request: Request, exc: Exception):
    # Never echo exception text to clients: it can carry keys, paths or upstream details.
    logger.error("Unhandled %s on %s", type(exc).__name__, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Something went wrong. Please try again."})


def client_ip(request: Request) -> str:
    # Vercel overwrites X-Forwarded-For with the real client address, so it's only
    # trusted there (or behind another proxy that's explicitly marked as trusted).
    if os.getenv("VERCEL") or os.getenv("TRUST_PROXY_HEADERS") == "true":
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def require_session(
    request: Request,
    authorization: Optional[str] = Header(default=None),
) -> str:
    token = request.cookies.get(auth.SESSION_COOKIE)
    if not token and authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    session_id = auth.verify_session(token)
    if not session_id:
        raise HTTPException(status_code=401, detail="Please enter the demo passcode.")
    return session_id


def enforce_question_limits(request: Request, session_id: str = Depends(require_session)) -> str:
    keys = {"session": session_id, "ip": client_ip(request), "global": "all"}
    for scope, limit, window in auth.question_limits():
        allowed, retry_after = _limiter.hit(f"q:{scope}:{keys[scope]}", limit, window)
        if not allowed:
            raise HTTPException(
                status_code=429,
                detail="Question limit reached for the demo. Please try again later.",
                headers={"Retry-After": str(retry_after)},
            )
    return session_id


def user_api_key(x_gemini_api_key: Optional[str] = Header(default=None)) -> Optional[str]:
    if not x_gemini_api_key:
        return None
    key = x_gemini_api_key.strip()
    if not _API_KEY_PATTERN.match(key):
        raise HTTPException(status_code=400, detail="That doesn't look like a valid Gemini API key.")
    return key


@router.get("/health")
def health():
    return {"status": "ok"}


@router.post("/auth")
def login(body: AuthRequest, request: Request, response: Response):
    # Only wrong passcodes count towards the limit, so visitors sharing an IP (an office
    # or campus network) can't lock each other out just by logging in.
    limit, window = auth.AUTH_ATTEMPTS
    key = f"auth_fail:{client_ip(request)}"
    allowed, retry_after = _limiter.peek(key, limit)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many attempts. Please wait and try again.",
            headers={"Retry-After": str(retry_after)},
        )
    if not auth.check_passcode(body.passcode):
        _limiter.hit(key, limit, window)
        raise HTTPException(status_code=401, detail="Incorrect passcode.")

    token, _ = auth.issue_session()
    response.set_cookie(
        auth.SESSION_COOKIE,
        token,
        max_age=auth.SESSION_TTL_SECONDS,
        httponly=True,
        secure=is_production() or request.url.scheme == "https",
        samesite="strict",
        path="/api",
    )
    # The token is also returned for server-side clients (the interim Streamlit app).
    return {"token": token, "expires_in": auth.SESSION_TTL_SECONDS}


@router.get("/session")
def session_status(_session: str = Depends(require_session)):
    """Lets the browser app check, on page load, whether its HttpOnly cookie is still valid."""
    return {"authenticated": True, "expires_in_max": auth.SESSION_TTL_SECONDS}


@router.post("/logout")
def logout(response: Response):
    response.delete_cookie(auth.SESSION_COOKIE, path="/api")
    return {"status": "ok"}


@router.post("/chat", response_model=ChatResponse)
def chat(
    request: ChatRequest,
    _session: str = Depends(enforce_question_limits),
    api_key: Optional[str] = Depends(user_api_key),
):
    response = get_chain().run(request.prompt, stream=False, api_key=api_key)
    return ChatResponse(
        answer=response["answer"],
        citations=response["citations"],
        metadata=response.get("metadata") or {"mode": "api"},
    )


def _sse(event: str, data) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@router.post("/chat/stream")
def chat_stream(
    request: ChatRequest,
    _session: str = Depends(enforce_question_limits),
    api_key: Optional[str] = Depends(user_api_key),
):
    """Server-sent events. The answer is fully generated and redacted before any token is sent."""

    def events() -> Iterator[str]:
        try:
            response = get_chain().run(request.prompt, stream=False, api_key=api_key)
            yield _sse("citations", response["citations"])
            words = response["answer"].split(" ")
            for i, word in enumerate(words):
                yield _sse("token", word + (" " if i < len(words) - 1 else ""))
            yield _sse("meta", response.get("metadata") or {"mode": "api"})
            yield _sse("done", {})
        except Exception as exc:
            logger.error("Stream failed with %s", type(exc).__name__)
            yield _sse("error", {"detail": "Something went wrong. Please try again."})

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.get("/chat/greeting")
@router.post("/chat/greeting")
def greeting():
    # Static on purpose: an LLM greeting cost a quota call on every new conversation.
    return {"greeting": GREETING}


app.include_router(router)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
