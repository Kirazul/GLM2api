#!/usr/bin/env python
# -*- coding: utf-8 -*-

import os
import sys
import psutil
from contextlib import asynccontextmanager
from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.core.config import settings
from app.core import openai
from app.utils.reload_config import RELOAD_CONFIG
from app.utils.logger import setup_logger
from app.providers import initialize_providers

from app.admin import routes as admin_routes
from app.admin import api as admin_api

from granian import Granian


# Setup logger
logger = setup_logger(log_dir="logs", debug_mode=settings.DEBUG_LOGGING)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Initialize Token database
    from app.services.token_dao import init_token_database
    await init_token_database()

    # Initialize request log database
    from app.services.request_log_dao import init_request_log_dao
    init_request_log_dao()

    # Initialize provider system
    initialize_providers()

    # Initialize token pool from database (Z.AI provider)
    from app.utils.token_pool import initialize_token_pool_from_db
    token_pool = await initialize_token_pool_from_db(
        provider="zai",
        failure_threshold=settings.TOKEN_FAILURE_THRESHOLD,
        recovery_timeout=settings.TOKEN_RECOVERY_TIMEOUT
    )

    if not token_pool and not settings.ANONYMOUS_MODE:
        logger.warning("⚠️ No available tokens found and anonymous mode is disabled, service may not work properly")

    # Start background task for log cleanup (optional)
    import asyncio
    async def cleanup_old_logs():
        """Background task to clean up old logs every 24 hours"""
        from app.services.request_log_dao import get_request_log_dao
        while True:
            try:
                await asyncio.sleep(86400)  # Wait 24 hours
                log_dao = get_request_log_dao()
                deleted_count = await log_dao.delete_old_logs(days=30)  # Keep logs for 30 days
                if deleted_count > 0:
                    logger.info(f"🧹 Cleaned up {deleted_count} old log entries")
            except Exception as e:
                logger.error(f"❌ Error cleaning up logs: {e}")

    # Start cleanup task in background
    cleanup_task = asyncio.create_task(cleanup_old_logs())

    yield

    # Cancel cleanup task
    cleanup_task.cancel()
    try:
        await cleanup_task
    except asyncio.CancelledError:
        pass

    logger.info("🔄 Application is shutting down...")


# Create FastAPI app with lifespan
# root_path is used for reverse proxy path prefix (e.g., /api or /path-prefix)
app = FastAPI(lifespan=lifespan, root_path=settings.ROOT_PATH)

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
)

# 挂载web端静态文件目录
try:
    app.mount("/static", StaticFiles(directory="app/static"), name="static")
except RuntimeError:
    # 如果 static 目录不存在，创建它
    os.makedirs("app/static/css", exist_ok=True)
    os.makedirs("app/static/js", exist_ok=True)
    app.mount("/static", StaticFiles(directory="app/static"), name="static")

# Include API routers
app.include_router(openai.router)

# Include admin routers
app.include_router(admin_routes.router)
app.include_router(admin_api.router)


@app.options("/")
async def handle_options():
    """Handle OPTIONS requests"""
    return Response(status_code=200)


@app.get("/")
async def root():
    """Root endpoint"""
    return {"message": "OpenAI Compatible API Server"}


def run_server():
    service_name = settings.SERVICE_NAME

    logger.info(f"🚀 Starting {service_name} service...")
    logger.info(f"📡 Listening on: 0.0.0.0:{settings.LISTEN_PORT}")
    logger.info(f"🔧 Debug mode: {'Enabled' if settings.DEBUG_LOGGING else 'Disabled'}")
    logger.info(f"🔐 Anonymous mode: {'Enabled' if settings.ANONYMOUS_MODE else 'Disabled'}")

    try:
        Granian(
            "main:app",
            interface="asgi",
            address="0.0.0.0",
            port=settings.LISTEN_PORT,
            reload=False,  # 生产环境请关闭热重载
            process_name=service_name,  # 设置进程名称
            **RELOAD_CONFIG,    # 热重载配置
        ).serve()
    except KeyboardInterrupt:
        logger.info("🛑 Received interrupt signal, shutting down service...")
    except Exception as e:
        logger.error(f"❌ Service startup failed: {e}")
        sys.exit(1)


if __name__ == "__main__":
    run_server()
