#!/usr/bin/env python
# -*- coding: utf-8 -*-

import time
import json
from typing import List, Dict, Any
from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import StreamingResponse, JSONResponse

from app.core.config import settings
from app.models.schemas import OpenAIRequest, Message, ModelsResponse, Model, OpenAIResponse, Choice, Usage
from app.utils.logger import get_logger
from app.providers import get_provider_router
from app.utils.token_pool import get_token_pool

logger = get_logger()
router = APIRouter()

# 全局提供商路由器实例
provider_router = None


def get_provider_router_instance():
    """获取提供商路由器实例"""
    global provider_router
    if provider_router is None:
        provider_router = get_provider_router()
    return provider_router


def create_chunk(chat_id: str, model: str, delta: Dict[str, Any], finish_reason: str = None) -> Dict[str, Any]:
    """创建标准的 OpenAI chunk 结构"""
    return {
        "choices": [{
            "delta": delta,
            "finish_reason": finish_reason,
            "index": 0,
            "logprobs": None,
        }],
        "created": int(time.time()),
        "id": chat_id,
        "model": model,
        "object": "chat.completion.chunk",
        "system_fingerprint": "fp_zai_001",
    }


async def handle_non_stream_response(stream_response, request: OpenAIRequest) -> JSONResponse:
    """Handle non-streaming response"""
    logger.info("📄 Starting to process non-streaming response")

    # Collect all streaming data
    full_content = []
    async for chunk_data in stream_response():
        if chunk_data.startswith("data: "):
            chunk_str = chunk_data[6:].strip()
            if chunk_str and chunk_str != "[DONE]":
                try:
                    chunk = json.loads(chunk_str)
                    if "choices" in chunk and chunk["choices"]:
                        choice = chunk["choices"][0]
                        if "delta" in choice and "content" in choice["delta"]:
                            content = choice["delta"]["content"]
                            if content:
                                full_content.append(content)
                except json.JSONDecodeError:
                    continue

    # 构建响应
    response_data = OpenAIResponse(
        id=f"chatcmpl-{int(time.time())}",
        object="chat.completion",
        created=int(time.time()),
        model=request.model,
        choices=[Choice(
            index=0,
            message=Message(
                role="assistant",
                content="".join(full_content),
                tool_calls=None
            ),
            finish_reason="stop"
        )],
        usage=Usage(
            prompt_tokens=0,
            completion_tokens=0,
            total_tokens=0
        )
    )

    logger.info("✅ Non-streaming response processing complete")
    return JSONResponse(content=response_data.model_dump(exclude_none=True))


@router.get("/v1/models")
async def list_models():
    """List available models from all providers"""
    try:
        router_instance = get_provider_router_instance()
        models_data = router_instance.get_models_list()
        return JSONResponse(content=models_data)
    except Exception as e:
        logger.error(f"❌ Failed to get model list: {e}")
        # Return default model list as fallback
        current_time = int(time.time())
        fallback_response = ModelsResponse(
            data=[
                Model(id=settings.GLM46_MODEL, created=current_time, owned_by="z.ai"),
                Model(id=settings.GLM46_THINKING_MODEL, created=current_time, owned_by="z.ai"),
                Model(id=settings.GLM46_SEARCH_MODEL, created=current_time, owned_by="z.ai"),
                Model(id=settings.GLM45_AIR_MODEL, created=current_time, owned_by="z.ai"),
            ]
        )
        return fallback_response


@router.post("/v1/chat/completions")
async def chat_completions(request: OpenAIRequest, authorization: str = Header(...)):
    """Handle chat completion requests with multi-provider architecture"""
    from app.services.request_log_dao import get_request_log_dao
    
    role = request.messages[0].role if request.messages else "unknown"
    logger.info(f"😶‍🌫️ Received client request - Model: {request.model}, Streaming: {request.stream}, Messages: {len(request.messages)}, Role: {role}, Tools: {len(request.tools) if request.tools else 0}")

    # Initialize logging variables
    start_time = time.time()
    provider = "unknown"
    success = False
    error_message = None
    log_dao = get_request_log_dao()

    try:
        # Validate API key (skip if SKIP_AUTH_TOKEN is enabled)
        if not settings.SKIP_AUTH_TOKEN:
            if not authorization.startswith("Bearer "):
                raise HTTPException(status_code=401, detail="Missing or invalid Authorization header")

            api_key = authorization[7:]
            if api_key != settings.AUTH_TOKEN:
                raise HTTPException(status_code=401, detail="Invalid API key")

        # 使用多提供商路由器处理请求
        router_instance = get_provider_router_instance()

        # 从路由器获取提供商信息
        provider_info = router_instance.get_provider_for_model(request.model)
        if provider_info:
            provider = provider_info.get("provider", "unknown")

        result = await router_instance.route_request(request)

        # 检查是否有错误
        if isinstance(result, dict) and "error" in result:
            error_info = result["error"]
            error_message = error_info["message"]

            if error_info.get("code") == "model_not_found":
                raise HTTPException(status_code=404, detail=error_info["message"])
            else:
                raise HTTPException(status_code=500, detail=error_info["message"])

        # Mark as successful if we reach here
        success = True

        # Handle response
        if request.stream:
            # Streaming response
            if hasattr(result, '__aiter__'):
                # Result is async generator
                response = StreamingResponse(
                    result,
                    media_type="text/event-stream",
                    headers={
                        "Cache-Control": "no-cache",
                        "Connection": "keep-alive",
                        "Access-Control-Allow-Origin": "*",
                    }
                )
                
                # Log successful request
                duration = time.time() - start_time
                try:
                    await log_dao.add_log(
                        provider=provider,
                        model=request.model,
                        success=True,
                        duration=duration,
                        error_message=None
                    )
                except Exception as log_error:
                    logger.error(f"Failed to log request: {log_error}")
                
                return response
            else:
                # 结果是字典，可能包含错误
                raise HTTPException(status_code=500, detail="Expected streaming response but got non-streaming result")
        else:
            # Non-streaming response
            if isinstance(result, dict):
                response = JSONResponse(content=result)
                
                # Log successful request
                duration = time.time() - start_time
                try:
                    await log_dao.add_log(
                        provider=provider,
                        model=request.model,
                        success=True,
                        duration=duration,
                        error_message=None
                    )
                except Exception as log_error:
                    logger.error(f"Failed to log request: {log_error}")
                
                return response
            else:
                # 如果是异步生成器，需要收集所有内容
                response = await handle_non_stream_response(result, request)
                
                # Log successful request
                duration = time.time() - start_time
                try:
                    await log_dao.add_log(
                        provider=provider,
                        model=request.model,
                        success=True,
                        duration=duration,
                        error_message=None
                    )
                except Exception as log_error:
                    logger.error(f"Failed to log request: {log_error}")
                
                return response

    except HTTPException as http_exc:
        # Log failed request
        duration = time.time() - start_time
        error_message = str(http_exc.detail)
        try:
            await log_dao.add_log(
                provider=provider,
                model=request.model,
                success=False,
                duration=duration,
                error_message=error_message
            )
        except Exception as log_error:
            logger.error(f"Failed to log request: {log_error}")
        
        # 重新抛出 HTTP 异常
        raise
    except Exception as e:
        # Log failed request
        duration = time.time() - start_time
        error_message = str(e)
        try:
            await log_dao.add_log(
                provider=provider,
                model=request.model,
                success=False,
                duration=duration,
                error_message=error_message
            )
        except Exception as log_error:
            logger.error(f"Failed to log request: {log_error}")
        
        logger.error(f"❌ 请求处理失败: {e}")
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")
