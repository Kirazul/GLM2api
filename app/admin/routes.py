"""
Admin Dashboard Routes Module
"""
from fastapi import APIRouter, Request, Form, Depends
from fastapi.templating import Jinja2Templates
from fastapi.responses import HTMLResponse
from datetime import datetime
import os

from app.admin.auth import require_auth

router = APIRouter(prefix="/admin", tags=["admin"])
templates = Jinja2Templates(directory="app/templates")


@router.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    """Login page"""
    return templates.TemplateResponse("login.html", {"request": request})


@router.get("/", response_class=HTMLResponse, dependencies=[Depends(require_auth)])
async def dashboard(request: Request):
    """Dashboard homepage"""
    from app.utils.token_pool import get_token_pool
    from app.services.token_dao import get_token_dao
    from app.services.request_log_dao import get_request_log_dao
    import time
    import psutil
    import os

    token_pool = get_token_pool()
    dao = get_token_dao()
    log_dao = get_request_log_dao()

    # Get Token pool status (in-memory)
    if token_pool:
        pool_status = token_pool.get_pool_status()
        available_tokens = pool_status.get("available_tokens", 0)
        total_tokens = pool_status.get("total_tokens", 0)
        healthy_tokens = pool_status.get("healthy_tokens", 0)
        user_tokens = pool_status.get("user_tokens", 0)
        guest_tokens = pool_status.get("guest_tokens", 0)
    else:
        available_tokens = 0
        total_tokens = 0
        healthy_tokens = 0
        user_tokens = 0
        guest_tokens = 0

    # Get request statistics from database (last 24 hours)
    try:
        recent_logs = await log_dao.get_recent_logs(limit=1000)  # Get more logs for better statistics
        
        total_requests = len(recent_logs)
        successful_requests = sum(1 for log in recent_logs if log.get('success', False))
        success_rate = round((successful_requests / total_requests * 100) if total_requests > 0 else 0, 1)
    except Exception as e:
        total_requests = 0
        successful_requests = 0
        success_rate = 0

    # Calculate service uptime
    try:
        # Get current process
        process = psutil.Process(os.getpid())
        create_time = process.create_time()
        uptime_seconds = time.time() - create_time
        
        # Format uptime
        if uptime_seconds < 60:
            uptime = f"{int(uptime_seconds)}s"
        elif uptime_seconds < 3600:
            uptime = f"{int(uptime_seconds // 60)}m {int(uptime_seconds % 60)}s"
        else:
            hours = int(uptime_seconds // 3600)
            minutes = int((uptime_seconds % 3600) // 60)
            uptime = f"{hours}h {minutes}m"
    except Exception:
        uptime = "N/A"

    # Compile statistics
    stats = {
        "uptime": uptime,
        "total_requests": total_requests,
        "successful_requests": successful_requests,
        "success_rate": success_rate,
        "available_tokens": available_tokens,
        "total_tokens": total_tokens,
        "healthy_tokens": healthy_tokens,
        "user_tokens": user_tokens,
        "guest_tokens": guest_tokens,
    }

    context = {
        "request": request,
        "stats": stats,
        "current_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    }

    return templates.TemplateResponse("index.html", context)


@router.get("/config", response_class=HTMLResponse, dependencies=[Depends(require_auth)])
async def config_page(request: Request):
    """Configuration management page"""
    from app.core.config import settings

    # Read .env file content
    env_content = ""
    try:
        with open(".env", "r", encoding="utf-8") as f:
            env_content = f.read()
    except FileNotFoundError:
        env_content = "# .env file does not exist"

    context = {
        "request": request,
        "config": {
            "SERVICE_NAME": settings.SERVICE_NAME,
            "LISTEN_PORT": settings.LISTEN_PORT,
            "DEBUG_LOGGING": settings.DEBUG_LOGGING,
            "ANONYMOUS_MODE": settings.ANONYMOUS_MODE,
            "AUTH_TOKEN": settings.AUTH_TOKEN,
            "SKIP_AUTH_TOKEN": settings.SKIP_AUTH_TOKEN,
            "TOOL_SUPPORT": settings.TOOL_SUPPORT,
            "TOKEN_FAILURE_THRESHOLD": settings.TOKEN_FAILURE_THRESHOLD,
            "TOKEN_RECOVERY_TIMEOUT": settings.TOKEN_RECOVERY_TIMEOUT,
            "SCAN_LIMIT": settings.SCAN_LIMIT,
            "LONGCAT_TOKEN": settings.LONGCAT_TOKEN or "",
            "DEFAULT_PROVIDER": settings.DEFAULT_PROVIDER,
        },
        "env_content": env_content,
    }
    return templates.TemplateResponse("config.html", context)


@router.get("/monitor", response_class=HTMLResponse, dependencies=[Depends(require_auth)])
async def monitor_page(request: Request):
    """Service monitoring page"""
    context = {
        "request": request,
    }
    return templates.TemplateResponse("monitor.html", context)


@router.get("/tokens", response_class=HTMLResponse, dependencies=[Depends(require_auth)])
async def tokens_page(request: Request):
    """Token management page"""
    context = {
        "request": request,
    }
    return templates.TemplateResponse("tokens.html", context)
