"""
Admin Dashboard API Interface
For returning HTML fragments called by htmx
"""
from fastapi import APIRouter, Request
from fastapi.templating import Jinja2Templates
from fastapi.responses import HTMLResponse, JSONResponse, Response
from datetime import datetime
from app.utils.logger import logger
import os

router = APIRouter(prefix="/admin/api", tags=["admin-api"])
templates = Jinja2Templates(directory="app/templates")


# ==================== Authentication API ====================

@router.post("/login")
async def login(request: Request):
    """Admin dashboard login"""
    from app.admin.auth import create_session

    try:
        data = await request.json()
        password = data.get("password", "")

        # Create session
        session_token = create_session(password)

        if session_token:
            # Login successful, set cookie
            response = JSONResponse({
                "success": True,
                "message": "Login successful"
            })
            response.set_cookie(
                key="admin_session",
                value=session_token,
                httponly=True,
                max_age=86400,  # 24 hours
                samesite="lax"
            )
            logger.info("✅ Admin dashboard login successful")
            return response
        else:
            # Password incorrect
            logger.warning("❌ Admin dashboard login failed: incorrect password")
            return JSONResponse({
                "success": False,
                "message": "Incorrect password"
            }, status_code=401)

    except Exception as e:
        logger.error(f"❌ Login exception: {e}")
        return JSONResponse({
            "success": False,
            "message": "Login failed"
        }, status_code=500)


@router.post("/logout")
async def logout(request: Request):
    """Admin dashboard logout"""
    from app.admin.auth import delete_session, get_session_token_from_request

    session_token = get_session_token_from_request(request)
    delete_session(session_token)

    # Clear cookie
    response = JSONResponse({
        "success": True,
        "message": "Logged out"
    })
    response.delete_cookie("admin_session")
    logger.info("✅ Admin dashboard logged out")
    return response


async def reload_settings():
    """Hot reload configuration (reload environment variables and update settings object)"""
    from app.core.config import settings
    from app.utils.logger import setup_logger
    from dotenv import load_dotenv

    # Reload .env file
    load_dotenv(override=True)

    # Recreate Settings object and update global configuration
    new_settings = type(settings)()

    # Update all attributes of global settings
    for field_name in new_settings.model_fields.keys():
        setattr(settings, field_name, getattr(new_settings, field_name))

    # Reinitialize logger (using new DEBUG_LOGGING configuration)
    setup_logger(log_dir="logs", debug_mode=settings.DEBUG_LOGGING)

    logger.info(f"🔄 Configuration hot reloaded (DEBUG_LOGGING={settings.DEBUG_LOGGING})")


@router.get("/token-pool", response_class=HTMLResponse)
async def get_token_pool_status(request: Request):
    """Get Token pool status (HTML fragment)"""
    from app.utils.token_pool import get_token_pool

    token_pool = get_token_pool()

    if not token_pool:
        # Token pool not initialized
        context = {
            "request": request,
            "tokens": [],
        }
        return templates.TemplateResponse("components/token_pool.html", context)

    # Get token status statistics
    pool_status = token_pool.get_pool_status()
    tokens_info = []

    for idx, token_info in enumerate(pool_status.get("tokens", []), 1):
        is_available = token_info.get("is_available", False)
        is_healthy = token_info.get("is_healthy", False)

        # Determine status and color
        if is_healthy:
            status = "Healthy"
            status_color = "bg-green-100 text-green-800"
        elif is_available:
            status = "Available"
            status_color = "bg-yellow-100 text-yellow-800"
        else:
            status = "Failed"
            status_color = "bg-red-100 text-red-800"

        # Format last used time
        last_success = token_info.get("last_success_time", 0)
        if last_success > 0:
            from datetime import datetime
            try:
                last_used = datetime.fromtimestamp(last_success).strftime("%Y-%m-%d %H:%M:%S")
            except:
                last_used = "Invalid timestamp"
        else:
            last_used = "Never used"

        # Format success rate
        success_rate = token_info.get("success_rate", "0%")
        if isinstance(success_rate, str) and success_rate.endswith('%'):
            success_rate_display = success_rate
        else:
            try:
                # Convert decimal to percentage
                rate_float = float(success_rate)
                success_rate_display = f"{rate_float * 100:.1f}%"
            except:
                success_rate_display = "0%"

        tokens_info.append({
            "index": idx,
            "key": token_info.get("token", "")[:20] + "...",
            "status": status,
            "status_color": status_color,
            "last_used": last_used,
            "failure_count": token_info.get("failure_count", 0),
            "success_rate": success_rate_display,
            "token_type": token_info.get("token_type", "unknown"),
            "total_requests": token_info.get("total_requests", 0),
            "success_count": token_info.get("success_count", 0),
        })

    context = {
        "request": request,
        "tokens": tokens_info,
    }

    return templates.TemplateResponse("components/token_pool.html", context)


@router.get("/recent-logs", response_class=HTMLResponse)
async def get_recent_logs(request: Request):
    """Get recent request logs (HTML fragment)"""
    from app.services.request_log_dao import get_request_log_dao
    
    log_dao = get_request_log_dao()
    
    try:
        # Get recent logs from database
        recent_logs = await log_dao.get_recent_logs(limit=20)  # Last 20 requests
        
        logs = []
        for log in recent_logs:
            # Format the log data for display
            timestamp = log.get('timestamp', '')
            if timestamp:
                try:
                    # Parse and format timestamp
                    dt = datetime.fromisoformat(timestamp.replace('Z', '+00:00'))
                    formatted_time = dt.strftime("%Y-%m-%d %H:%M:%S")
                except:
                    formatted_time = timestamp
            else:
                formatted_time = "N/A"
            
            # Format duration
            duration = log.get('duration', 0)
            if duration:
                duration_str = f"{duration:.2f}s"
            else:
                duration_str = "N/A"
            
            # Determine status code based on success
            status_code = 200 if log.get('success', False) else 500
            
            logs.append({
                "timestamp": formatted_time,
                "endpoint": "/v1/chat/completions",  # Default endpoint
                "model": log.get('model', 'unknown'),
                "status": status_code,
                "duration": duration_str,
                "provider": log.get('provider', 'unknown').upper(),
                "success": log.get('success', False),
                "error_message": log.get('error_message', '')
            })
            
    except Exception as e:
        logger.error(f"Failed to get recent logs: {e}")
        # Fallback to empty logs
        logs = []

    context = {
        "request": request,
        "logs": logs,
    }

    return templates.TemplateResponse("components/recent_logs.html", context)


@router.get("/dashboard-stats", response_class=HTMLResponse)
async def get_dashboard_stats(request: Request):
    """Get dashboard statistics (HTML fragment for live updates)"""
    from app.utils.token_pool import get_token_pool
    from app.services.request_log_dao import get_request_log_dao
    import time
    import psutil
    import os

    token_pool = get_token_pool()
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
        logger.error(f"Failed to get request statistics: {e}")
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

    # Create stats HTML fragment
    stats_html = f"""
    <div class="grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-4">
        <!-- Uptime -->
        <div class="bg-white overflow-hidden shadow rounded-lg">
            <div class="p-5">
                <div class="flex items-center">
                    <div class="flex-shrink-0">
                        <svg class="h-6 w-6 text-indigo-600" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                            <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z" />
                        </svg>
                    </div>
                    <div class="ml-5 w-0 flex-1">
                        <dl>
                            <dt class="text-sm font-medium text-gray-500 truncate">Uptime</dt>
                            <dd class="text-2xl font-semibold text-gray-900">{uptime}</dd>
                        </dl>
                    </div>
                </div>
            </div>
        </div>

        <!-- Total requests -->
        <div class="bg-white overflow-hidden shadow rounded-lg">
            <div class="p-5">
                <div class="flex items-center">
                    <div class="flex-shrink-0">
                        <svg class="h-6 w-6 text-green-600" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                            <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z" />
                        </svg>
                    </div>
                    <div class="ml-5 w-0 flex-1">
                        <dl>
                            <dt class="text-sm font-medium text-gray-500 truncate">Total Requests</dt>
                            <dd class="text-2xl font-semibold text-gray-900">{total_requests}</dd>
                        </dl>
                    </div>
                </div>
            </div>
        </div>

        <!-- Success rate -->
        <div class="bg-white overflow-hidden shadow rounded-lg">
            <div class="p-5">
                <div class="flex items-center">
                    <div class="flex-shrink-0">
                        <svg class="h-6 w-6 text-blue-600" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                            <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M13 7h8m0 0v8m0-8l-8 8-4-4-6 6" />
                        </svg>
                    </div>
                    <div class="ml-5 w-0 flex-1">
                        <dl>
                            <dt class="text-sm font-medium text-gray-500 truncate">Success Rate</dt>
                            <dd class="text-2xl font-semibold text-gray-900">{success_rate}%</dd>
                        </dl>
                    </div>
                </div>
            </div>
        </div>

        <!-- Token pool status -->
        <div class="bg-white overflow-hidden shadow rounded-lg">
            <div class="p-5">
                <div class="flex items-center">
                    <div class="flex-shrink-0">
                        {"<svg class='h-6 w-6 text-green-600' fill='none' viewBox='0 0 24 24' stroke='currentColor'><path stroke-linecap='round' stroke-linejoin='round' stroke-width='2' d='M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z' /></svg>" if healthy_tokens >= total_tokens * 0.8 else ("<svg class='h-6 w-6 text-yellow-600' fill='none' viewBox='0 0 24 24' stroke='currentColor'><path stroke-linecap='round' stroke-linejoin='round' stroke-width='2' d='M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z' /></svg>" if healthy_tokens >= total_tokens * 0.5 else "<svg class='h-6 w-6 text-red-600' fill='none' viewBox='0 0 24 24' stroke='currentColor'><path stroke-linecap='round' stroke-linejoin='round' stroke-width='2' d='M12 8v4m0 4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z' /></svg>")}
                    </div>
                    <div class="ml-5 w-0 flex-1">
                        <dl>
                            <dt class="text-sm font-medium text-gray-500 truncate">Token Pool Health</dt>
                            <dd class="flex items-baseline">
                                <span class="text-2xl font-semibold text-gray-900">{healthy_tokens}/{total_tokens}</span>
                                {f'<span class="ml-2 text-sm font-medium text-yellow-600">({guest_tokens} anonymous)</span>' if guest_tokens > 0 else ''}
                            </dd>
                            <dd class="mt-1 text-xs text-gray-500">Available: {available_tokens} | Authenticated: {user_tokens}</dd>
                        </dl>
                    </div>
                </div>
            </div>
        </div>
    </div>
    """

    return HTMLResponse(content=stats_html)


@router.post("/config/save")
async def save_config(request: Request):
    """Save configuration to .env file and hot reload"""
    try:
        form_data = await request.form()

        # Build .env content
        env_lines = [
            "# Z.AI2API Configuration File",
            "",
            "# ========== Server Configuration ==========",
            f"SERVICE_NAME={form_data.get('service_name', 'Z.AI2API')}",
            f"LISTEN_PORT={form_data.get('listen_port', '8080')}",
            f"DEBUG_LOGGING={'true' if 'debug_logging' in form_data else 'false'}",
            "",
            "# ========== Authentication Configuration ==========",
            f"AUTH_TOKEN={form_data.get('auth_token', 'sk-your-api-key')}",
            f"SKIP_AUTH_TOKEN={'true' if 'skip_auth_token' in form_data else 'false'}",
            f"ANONYMOUS_MODE={'true' if 'anonymous_mode' in form_data else 'false'}",
            "",
            "# ========== Feature Configuration ==========",
            f"TOOL_SUPPORT={'true' if 'tool_support' in form_data else 'false'}",
            f"SCAN_LIMIT={form_data.get('scan_limit', '200000')}",
            "",
            "# ========== Token Pool Configuration ==========",
            f"TOKEN_FAILURE_THRESHOLD={form_data.get('token_failure_threshold', '3')}",
            f"TOKEN_RECOVERY_TIMEOUT={form_data.get('token_recovery_timeout', '1800')}",
            "",
            "# ========== Provider Configuration ==========",
            f"DEFAULT_PROVIDER={form_data.get('default_provider', 'zai')}",
        ]

        # LongCat Token (optional)
        longcat_token = form_data.get('longcat_token', '').strip()
        if longcat_token:
            env_lines.append(f"LONGCAT_TOKEN={longcat_token}")

        # Write .env file
        with open(".env", "w", encoding="utf-8") as f:
            f.write("\n".join(env_lines))

        logger.info("✅ Configuration file saved")

        # Hot reload configuration
        await reload_settings()

        return HTMLResponse("""
        <div class="bg-green-100 border border-green-400 text-green-700 px-4 py-3 rounded relative" role="alert">
            <strong class="font-bold">Success!</strong>
            <span class="block sm:inline">Configuration saved and reloaded successfully</span>
        </div>
        """)

    except Exception as e:
        logger.error(f"❌ Configuration save failed: {str(e)}")
        return HTMLResponse(f"""
        <div class="bg-red-100 border border-red-400 text-red-700 px-4 py-3 rounded relative" role="alert">
            <strong class="font-bold">Error!</strong>
            <span class="block sm:inline">Save failed: {str(e)}</span>
        </div>
        """)


@router.get("/env-preview")
async def get_env_preview():
    """Get .env file preview"""
    try:
        with open(".env", "r", encoding="utf-8") as f:
            content = f.read()
        return HTMLResponse(f"<pre>{content}</pre>")
    except FileNotFoundError:
        return HTMLResponse("<pre># .env file does not exist</pre>")
    except Exception as e:
        return HTMLResponse(f"<pre># Read failed: {str(e)}</pre>")


@router.get("/provider-status", response_class=HTMLResponse)
async def get_provider_status(request: Request):
    """Get provider status details (HTML fragment)"""
    from app.services.token_dao import get_token_dao

    dao = get_token_dao()

    # Get statistics for all providers
    providers = ["zai", "k2think", "longcat"]
    provider_stats_list = []

    for provider in providers:
        stats = await dao.get_provider_stats(provider)
        tokens = await dao.get_tokens_by_provider(provider, enabled_only=False)

        # Calculate success rate
        total_requests = stats.get("total_requests", 0) or 0
        successful_requests = stats.get("successful_requests", 0) or 0
        failed_requests = stats.get("failed_requests", 0) or 0

        if total_requests > 0:
            success_rate = f"{(successful_requests / total_requests * 100):.1f}%"
        else:
            success_rate = "N/A"

        # Token type statistics
        user_tokens = sum(1 for t in tokens if t.get("token_type") == "user")
        guest_tokens = sum(1 for t in tokens if t.get("token_type") == "guest")
        unknown_tokens = sum(1 for t in tokens if t.get("token_type") == "unknown")

        provider_stats_list.append({
            "name": provider,  # lowercase name (for URL parameters)
            "name_upper": provider.upper(),  # uppercase name (for display)
            "display_name": {
                "zai": "Z.AI",
                "k2think": "K2Think",
                "longcat": "LongCat"
            }.get(provider, provider.upper()),
            "total_tokens": stats.get("total_tokens", 0) or 0,
            "enabled_tokens": stats.get("enabled_tokens", 0) or 0,
            "user_tokens": user_tokens,
            "guest_tokens": guest_tokens,
            "unknown_tokens": unknown_tokens,
            "total_requests": total_requests,
            "successful_requests": successful_requests,
            "failed_requests": failed_requests,
            "success_rate": success_rate,
        })

    context = {
        "request": request,
        "providers": provider_stats_list,
    }

    return templates.TemplateResponse("components/provider_status.html", context)


@router.get("/live-logs", response_class=HTMLResponse)
async def get_live_logs():
    """Get real-time logs (latest 50 lines)"""
    import os
    from datetime import datetime

    logs = []

    # Try to read log files
    log_dir = "logs"
    if os.path.exists(log_dir):
        log_files = sorted([f for f in os.listdir(log_dir) if f.endswith('.log')], reverse=True)
        if log_files:
            log_file = os.path.join(log_dir, log_files[0])
            try:
                with open(log_file, 'r', encoding='utf-8') as f:
                    # Read last 50 lines
                    lines = f.readlines()[-50:]
                    logs = lines
            except Exception as e:
                logs = [f"# [{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] Failed to read logs: {str(e)}"]

    if not logs:
        logs = [f"# [{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] No log data available"]

    html = ""
    for log in logs:
        log_line = log.strip()
        if not log_line:
            continue

        # Set color and style based on log level
        if "ERROR" in log_line or "CRITICAL" in log_line:
            color_class = "text-red-400 font-semibold"
            icon = "❌"
        elif "WARNING" in log_line or "WARN" in log_line:
            color_class = "text-yellow-400"
            icon = "⚠️"
        elif "SUCCESS" in log_line or "✅" in log_line:
            color_class = "text-green-400"
            icon = "✅"
        elif "INFO" in log_line:
            color_class = "text-blue-400"
            icon = "ℹ️"
        elif "DEBUG" in log_line:
            color_class = "text-gray-400 text-xs"
            icon = "🔍"
        else:
            color_class = "text-gray-300"
            icon = "•"

        # Escape HTML special characters
        log_escaped = log_line.replace('<', '&lt;').replace('>', '&gt;')

        html += f'<div class="{color_class} py-0.5 hover:bg-gray-800 px-2 rounded transition-colors">{icon} {log_escaped}</div>'

    return HTMLResponse(html)


# ==================== Token Management API ====================

@router.get("/tokens/list", response_class=HTMLResponse)
async def get_tokens_list(request: Request, provider: str = "zai"):
    """Get Token list (HTML fragment)"""
    from app.services.token_dao import get_token_dao

    dao = get_token_dao()
    tokens = await dao.get_tokens_by_provider(provider, enabled_only=False)

    context = {
        "request": request,
        "tokens": tokens,
        "provider": provider
    }

    return templates.TemplateResponse("components/token_list.html", context)


@router.post("/tokens/add")
async def add_tokens(request: Request):
    """Add Token"""
    from app.services.token_dao import get_token_dao
    from app.utils.token_pool import get_token_pool

    form_data = await request.form()
    provider = form_data.get("provider", "zai")
    single_token = form_data.get("single_token", "").strip()
    bulk_tokens = form_data.get("bulk_tokens", "").strip()

    dao = get_token_dao()
    added_count = 0
    failed_count = 0

    # Add single Token (with validation)
    if single_token:
        token_id = await dao.add_token(provider, single_token, validate=True)
        if token_id:
            added_count += 1
        else:
            failed_count += 1

    # Bulk add Tokens (with validation)
    if bulk_tokens:
        # Support newline and comma separation
        tokens = []
        for line in bulk_tokens.split('\n'):
            line = line.strip()
            if ',' in line:
                tokens.extend([t.strip() for t in line.split(',') if t.strip()])
            elif line:
                tokens.append(line)

        success, failed = await dao.bulk_add_tokens(provider, tokens, validate=True)
        added_count += success
        failed_count += failed

    # Sync Token pool status (if there are successfully added Tokens)
    if added_count > 0:
        pool = get_token_pool()
        if pool:
            await pool.sync_from_database(provider)
            logger.info(f"✅ Token pool synced, added {added_count} Tokens ({provider})")

    # Generate response
    if added_count > 0 and failed_count == 0:
        return HTMLResponse(f"""
        <div class="bg-green-100 border border-green-400 text-green-700 px-4 py-3 rounded relative" role="alert">
            <strong class="font-bold">Success!</strong>
            <span class="block sm:inline">Added {added_count} valid Tokens</span>
        </div>
        """)
    elif added_count > 0 and failed_count > 0:
        return HTMLResponse(f"""
        <div class="bg-yellow-100 border border-yellow-400 text-yellow-700 px-4 py-3 rounded relative" role="alert">
            <strong class="font-bold">Partial Success!</strong>
            <span class="block sm:inline">Added {added_count} Tokens, {failed_count} failed (possibly duplicate, invalid, or anonymous Tokens)</span>
        </div>
        """)
    else:
        return HTMLResponse("""
        <div class="bg-red-100 border border-red-400 text-red-700 px-4 py-3 rounded relative" role="alert">
            <strong class="font-bold">Failed!</strong>
            <span class="block sm:inline">All Token additions failed (possibly duplicate, invalid, or anonymous Tokens)</span>
        </div>
        """)


@router.post("/tokens/toggle/{token_id}")
async def toggle_token(token_id: int, enabled: bool):
    """Toggle Token enabled status"""
    from app.services.token_dao import get_token_dao
    from app.utils.token_pool import get_token_pool

    dao = get_token_dao()
    await dao.update_token_status(token_id, enabled)

    # Sync Token pool status
    pool = get_token_pool()
    if pool:
        # Get Token provider information
        async with dao.get_connection() as conn:
            cursor = await conn.execute("SELECT provider FROM tokens WHERE id = ?", (token_id,))
            row = await cursor.fetchone()
            if row:
                provider = row[0]
                await pool.sync_from_database(provider)
                logger.info(f"✅ Token pool synced ({provider})")

    # Return different styled buttons based on status
    if enabled:
        button_class = "bg-green-100 text-green-800 hover:bg-green-200"
        indicator_class = "bg-green-500"
        label = "Enabled"
        next_state = "false"
    else:
        button_class = "bg-red-100 text-red-800 hover:bg-red-200"
        indicator_class = "bg-red-500"
        label = "Disabled"
        next_state = "true"

    return HTMLResponse(f"""
    <button hx-post="/admin/api/tokens/toggle/{token_id}?enabled={next_state}"
            hx-swap="outerHTML"
            class="inline-flex items-center px-2.5 py-0.5 text-xs font-semibold rounded-full transition-colors {button_class}">
        <span class="h-2 w-2 rounded-full mr-1.5 {indicator_class}"></span>
        {label}
    </button>
    """)


@router.delete("/tokens/delete/{token_id}")
async def delete_token(token_id: int):
    """Delete Token"""
    from app.services.token_dao import get_token_dao
    from app.utils.token_pool import get_token_pool

    dao = get_token_dao()

    # Get Token information to determine provider
    async with dao.get_connection() as conn:
        cursor = await conn.execute("SELECT provider FROM tokens WHERE id = ?", (token_id,))
        row = await cursor.fetchone()
        provider = row[0] if row else "zai"

    await dao.delete_token(token_id)

    # Sync Token pool status
    pool = get_token_pool()
    if pool:
        await pool.sync_from_database(provider)
        logger.info(f"✅ Token pool synced ({provider})")

    return HTMLResponse("")  # Return empty content, let htmx remove element


@router.get("/tokens/stats", response_class=HTMLResponse)
async def get_tokens_stats(request: Request, provider: str = "zai"):
    """Get Token statistics (HTML fragment)"""
    from app.services.token_dao import get_token_dao

    dao = get_token_dao()

    # Get provider statistics
    stats = await dao.get_provider_stats(provider)

    # Get all tokens for type statistics
    tokens = await dao.get_tokens_by_provider(provider, enabled_only=False)

    user_tokens = sum(1 for t in tokens if t.get("token_type") == "user")
    guest_tokens = sum(1 for t in tokens if t.get("token_type") == "guest")
    unknown_tokens = sum(1 for t in tokens if t.get("token_type") == "unknown")

    stats_data = {
        "total_tokens": stats.get("total_tokens", 0) or 0,
        "enabled_tokens": stats.get("enabled_tokens", 0) or 0,
        "user_tokens": user_tokens,
        "guest_tokens": guest_tokens,
        "unknown_tokens": unknown_tokens,
        "total_requests": stats.get("total_requests", 0) or 0,
        "successful_requests": stats.get("successful_requests", 0) or 0,
        "failed_requests": stats.get("failed_requests", 0) or 0,
    }

    context = {
        "request": request,
        "stats": stats_data,
        "provider": provider
    }

    return templates.TemplateResponse("components/token_stats.html", context)


@router.post("/tokens/validate")
async def validate_tokens(request: Request):
    """Batch validate tokens"""
    from app.services.token_dao import get_token_dao

    form_data = await request.form()
    provider = form_data.get("provider", "zai")

    dao = get_token_dao()

    # Execute batch validation
    stats = await dao.validate_all_tokens(provider)

    valid_count = stats.get("valid", 0)
    guest_count = stats.get("guest", 0)
    invalid_count = stats.get("invalid", 0)

    # Generate notification message
    if guest_count > 0:
        message_class = "bg-yellow-100 border-yellow-400 text-yellow-700"
        message = f"Validation complete: {valid_count} valid, {guest_count} anonymous, {invalid_count} invalid. Anonymous tokens have been marked."
    elif invalid_count > 0:
        message_class = "bg-blue-100 border-blue-400 text-blue-700"
        message = f"Validation complete: {valid_count} valid, {invalid_count} invalid."
    else:
        message_class = "bg-green-100 border-green-400 text-green-700"
        message = f"Validation complete: All {valid_count} tokens are valid!"

    return HTMLResponse(f"""
    <div class="{message_class} border px-4 py-3 rounded relative" role="alert">
        <strong class="font-bold">Batch Validation Complete!</strong>
        <span class="block sm:inline">{message}</span>
    </div>
    """)


@router.post("/tokens/validate-single/{token_id}")
async def validate_single_token(request: Request, token_id: int):
    """Validate single token and return updated row"""
    from app.services.token_dao import get_token_dao

    dao = get_token_dao()

    # Validate token
    is_valid = await dao.validate_and_update_token(token_id)

    # Get updated token information
    async with dao.get_connection() as conn:
        cursor = await conn.execute("""
            SELECT t.*, ts.total_requests, ts.successful_requests, ts.failed_requests,
                   ts.last_success_time, ts.last_failure_time
            FROM tokens t
            LEFT JOIN token_stats ts ON t.id = ts.token_id
            WHERE t.id = ?
        """, (token_id,))
        row = await cursor.fetchone()

    if row:
        # 返回更新后的单行 HTML
        token = dict(row)
        context = {
            "request": request,
            "token": token,
        }
        # 使用单行模板渲染
        return templates.TemplateResponse("components/token_row.html", context)
    else:
        return HTMLResponse("")


@router.post("/tokens/health-check")
async def health_check_tokens(request: Request):
    """执行 Token 池健康检查"""
    from app.utils.token_pool import get_token_pool

    form_data = await request.form()
    provider = form_data.get("provider", "zai")

    pool = get_token_pool()

    if not pool:
        return HTMLResponse("""
        <div class="bg-yellow-100 border border-yellow-400 text-yellow-700 px-4 py-3 rounded relative" role="alert">
            <strong class="font-bold">提示！</strong>
            <span class="block sm:inline">Token 池未初始化，请重启服务。</span>
        </div>
        """)

    # 执行健康检查
    await pool.health_check_all()

    # 获取健康状态
    status = pool.get_pool_status()
    healthy_count = status.get("healthy_tokens", 0)
    total_count = status.get("total_tokens", 0)

    if healthy_count == total_count:
        message_class = "bg-green-100 border-green-400 text-green-700"
        message = f"All {total_count} tokens are healthy!"
    elif healthy_count > 0:
        message_class = "bg-blue-100 border-blue-400 text-blue-700"
        message = f"Health check complete: {healthy_count}/{total_count} tokens healthy."
    else:
        message_class = "bg-red-100 border-red-400 text-red-700"
        message = f"Warning: 0/{total_count} tokens healthy, please check configuration."

    return HTMLResponse(f"""
    <div class="{message_class} border px-4 py-3 rounded relative" role="alert">
        <strong class="font-bold">Health Check Complete!</strong>
        <span class="block sm:inline">{message}</span>
    </div>
    """)


@router.post("/tokens/sync-pool")
async def sync_token_pool(request: Request):
    """手动同步 Token 池（从数据库重新加载）"""
    from app.utils.token_pool import get_token_pool

    form_data = await request.form()
    provider = form_data.get("provider", "zai")

    pool = get_token_pool()

    if not pool:
        return HTMLResponse("""
        <div class="bg-yellow-100 border border-yellow-400 text-yellow-700 px-4 py-3 rounded relative" role="alert">
            <strong class="font-bold">提示！</strong>
            <span class="block sm:inline">Token 池未初始化，请重启服务。</span>
        </div>
        """)

    # 从数据库同步
    await pool.sync_from_database(provider)

    # 获取同步后的状态
    status = pool.get_pool_status()
    total_count = status.get("total_tokens", 0)
    available_count = status.get("available_tokens", 0)
    user_count = status.get("user_tokens", 0)

    logger.info(f"✅ Token pool manual sync complete: {provider}, total {total_count} tokens, available {available_count}, authenticated users {user_count}")

    if total_count == 0:
        message_class = "bg-yellow-100 border-yellow-400 text-yellow-700"
        message = f"Sync complete: No available {provider.upper()} tokens currently, please enable tokens in database."
    elif available_count == 0:
        message_class = "bg-orange-100 border-orange-400 text-orange-700"
        message = f"Sync complete: Total {total_count} tokens, but no available tokens (may all be disabled)."
    else:
        message_class = "bg-green-100 border-green-400 text-green-700"
        message = f"Sync complete: Total {total_count} tokens, {available_count} available, {user_count} authenticated users."

    return HTMLResponse(f"""
    <div class="{message_class} border px-4 py-3 rounded relative" role="alert">
        <strong class="font-bold">Token Pool Sync Complete!</strong>
        <span class="block sm:inline">{message}</span>
    </div>
    """)
