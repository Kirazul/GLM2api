#!/usr/bin/env python
# -*- coding: utf-8 -*-

"""
Z.AI Provider Adapter
"""

import json
import time
import uuid
import httpx
import hmac
import hashlib
import base64
import asyncio
from urllib.parse import urlencode
import os
import uuid
import random
from datetime import datetime
from typing import Dict, List, Any, Optional, AsyncGenerator, Union
from app.utils.user_agent import get_random_user_agent
from app.utils.fe_version import get_latest_fe_version
from app.utils.signature import generate_signature
from app.providers.base import BaseProvider, ProviderConfig
from app.models.schemas import OpenAIRequest, Message
from app.core.config import settings
from app.utils.logger import get_logger
from app.utils.token_pool import get_token_pool
from app.utils.tool_call_handler import (
    process_messages_with_tools,
    parse_and_extract_tool_calls,
)

logger = get_logger()

def generate_uuid() -> str:
    """Generate UUID v4"""
    return str(uuid.uuid4())

def get_zai_dynamic_headers(chat_id: str = "") -> Dict[str, str]:
    """Generate Z.AI specific dynamic browser headers"""
    browser_choices = ["chrome", "chrome", "chrome", "edge", "edge", "firefox", "safari"]
    browser_type = random.choice(browser_choices)
    user_agent = get_random_user_agent(browser_type)
    fe_version = get_latest_fe_version()

    chrome_version = "139"
    edge_version = "139"

    if "Chrome/" in user_agent:
        try:
            chrome_version = user_agent.split("Chrome/")[1].split(".")[0]
        except:
            pass

    if "Edg/" in user_agent:
        try:
            edge_version = user_agent.split("Edg/")[1].split(".")[0]
            sec_ch_ua = f'"Microsoft Edge";v="{edge_version}", "Chromium";v="{chrome_version}", "Not_A Brand";v="24"'
        except:
            sec_ch_ua = f'"Not_A Brand";v="8", "Chromium";v="{chrome_version}", "Google Chrome";v="{chrome_version}"'
    elif "Firefox/" in user_agent:
        sec_ch_ua = None
    else:
        sec_ch_ua = f'"Not_A Brand";v="8", "Chromium";v="{chrome_version}", "Google Chrome";v="{chrome_version}"'

    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "Connection": "keep-alive",
        "Cache-Control": "no-cache",
        "User-Agent": user_agent,
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "X-FE-Version": fe_version,
        "Origin": "https://chat.z.ai",
    }

    if sec_ch_ua:
        headers["sec-ch-ua"] = sec_ch_ua
        headers["sec-ch-ua-mobile"] = "?0"
        headers["sec-ch-ua-platform"] = '"Windows"'

    if chat_id:
        headers["Referer"] = f"https://chat.z.ai/c/{chat_id}"
    else:
        headers["Referer"] = "https://chat.z.ai/"

    return headers

def _urlsafe_b64decode(data: str) -> bytes:
    """Decode a URL-safe base64 string with proper padding."""
    if isinstance(data, str):
        data_bytes = data.encode("utf-8")
    else:
        data_bytes = data
    padding = b"=" * (-len(data_bytes) % 4)
    return base64.urlsafe_b64decode(data_bytes + padding)


def _decode_jwt_payload(token: str) -> Dict[str, Any]:
    """Decode JWT payload without verification to extract metadata."""
    try:
        parts = token.split(".")
        if len(parts) < 2:
            return {}
        payload_raw = _urlsafe_b64decode(parts[1])
        return json.loads(payload_raw.decode("utf-8", errors="ignore"))
    except Exception:
        return {}


def _extract_user_id_from_token(token: str) -> str:
    """Extract user_id from a JWT's payload. Fallback to 'guest'."""
    payload = _decode_jwt_payload(token) if token else {}
    for key in ("id", "user_id", "uid", "sub"):
        val = payload.get(key)
        if isinstance(val, (str, int)) and str(val):
            return str(val)
    return "guest"



class ZAIProvider(BaseProvider):
    """Z.AI Provider"""
    
    def __init__(self):
        config = ProviderConfig(
            name="zai",
            api_endpoint=settings.API_ENDPOINT,
            timeout=30,
            headers=get_zai_dynamic_headers()
        )
        super().__init__(config)
        
        # Z.AI specific configuration
        self.base_url = "https://chat.z.ai"
        self.auth_url = f"{self.base_url}/api/v1/auths/"
        
        # Model mapping
        self.model_mapping = {
            settings.GLM45_MODEL: "0727-360B-API",  # GLM-4.5
            settings.GLM45_THINKING_MODEL: "0727-360B-API",  # GLM-4.5-Thinking
            settings.GLM45_SEARCH_MODEL: "0727-360B-API",  # GLM-4.5-Search
            settings.GLM45_AIR_MODEL: "0727-106B-API",  # GLM-4.5-Air
            settings.GLM45V_MODEL: "glm-4.5v",  # GLM-4.5V multimodal
            settings.GLM46_MODEL: "GLM-4-6-API-V1",  # GLM-4.6
            settings.GLM46_THINKING_MODEL: "GLM-4-6-API-V1",  # GLM-4.6-Thinking
            settings.GLM46_SEARCH_MODEL: "GLM-4-6-API-V1",  # GLM-4.6-Search
            settings.GLM46_ADVANCED_SEARCH_MODEL: "GLM-4-6-API-V1",  # GLM-4.6-advanced-search
        }
    
    def get_supported_models(self) -> List[str]:
        """Get list of supported models"""
        return [
            settings.GLM45_MODEL,
            settings.GLM45_THINKING_MODEL,
            settings.GLM45_SEARCH_MODEL,
            settings.GLM45_AIR_MODEL,
            settings.GLM45V_MODEL,
            settings.GLM46_MODEL,
            settings.GLM46_THINKING_MODEL,
            settings.GLM46_SEARCH_MODEL,
            settings.GLM46_ADVANCED_SEARCH_MODEL,
        ]

    def _get_proxy_config(self) -> Optional[str]:
        """Get proxy configuration from settings"""
        # In httpx 0.28.1, proxy parameter expects a single URL string
        # Support HTTP_PROXY, HTTPS_PROXY and SOCKS5_PROXY
        
        if settings.HTTPS_PROXY:
            self.logger.info(f"🔄 Using HTTPS proxy: {settings.HTTPS_PROXY}")
            return settings.HTTPS_PROXY
            
        if settings.HTTP_PROXY:
            self.logger.info(f"🔄 Using HTTP proxy: {settings.HTTP_PROXY}")
            return settings.HTTP_PROXY
            
        if settings.SOCKS5_PROXY:
            self.logger.info(f"🔄 Using SOCKS5 proxy: {settings.SOCKS5_PROXY}")
            return settings.SOCKS5_PROXY

        return None

    async def get_token(self) -> str:
        """Get authentication token"""
        # If anonymous mode is enabled, only try to get guest token
        if settings.ANONYMOUS_MODE:
            max_retries = 3
            retry_count = 0
            
            while retry_count < max_retries:
                try:
                    headers = get_zai_dynamic_headers()
                    self.logger.debug(f"Attempting to get guest token (attempt {retry_count + 1}): {self.auth_url}")
                    self.logger.debug(f"Request headers: {headers}")

                    # Get proxy configuration
                    proxies = self._get_proxy_config()

                    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True, proxy=proxies) as client:
                        response = await client.get(self.auth_url, headers=headers)
                        
                        self.logger.debug(f"Response status code: {response.status_code}")
                        self.logger.debug(f"Response headers: {dict(response.headers)}")
                        
                        if response.status_code == 200:
                            data = response.json()
                            self.logger.debug(f"Response data: {data}")
                            
                            token = data.get("token", "")
                            if token:
                                # Determine token type (by checking email or user_id)
                                email = data.get("email", "")
                                is_guest = "@guest.com" in email or "Guest-" in email
                                token_type = "Anonymous User" if is_guest else "Authenticated User"
                                self.logger.info(f"✅ Token obtained successfully ({token_type}): {token[:20]}...")
                                return token
                            else:
                                self.logger.warning(f"Token field not found in response: {data}")
                        elif response.status_code == 405:
                            # WAF blocked
                            self.logger.error(f"🚫 Request blocked by WAF (status code 405), request headers may be identified as abnormal, please try again later...")
                            break
                        else:
                            self.logger.warning(f"HTTP request failed, status code: {response.status_code}")
                            try:
                                error_data = response.json()
                                self.logger.warning(f"Error response: {error_data}")
                            except:
                                self.logger.warning(f"Error response text: {response.text}")
                                
                except httpx.TimeoutException as e:
                    self.logger.warning(f"Request timeout (attempt {retry_count + 1}): {e}")
                except httpx.ConnectError as e:
                    self.logger.warning(f"Connection error (attempt {retry_count + 1}): {e}")
                except httpx.HTTPStatusError as e:
                    self.logger.warning(f"HTTP status error (attempt {retry_count + 1}): {e}")
                except json.JSONDecodeError as e:
                    self.logger.warning(f"JSON parsing error (attempt {retry_count + 1}): {e}")
                except Exception as e:
                    self.logger.warning(f"Failed to get guest token asynchronously (attempt {retry_count + 1}): {e}")
                    import traceback
                    self.logger.debug(f"Error stack trace: {traceback.format_exc()}")
                
                retry_count += 1
                if retry_count < max_retries:
                    self.logger.info(f"Waiting 2 seconds before retry...")
                    await asyncio.sleep(2)

            # In anonymous mode, if getting guest token fails, return empty directly
            self.logger.error("❌ Failed to get guest token in anonymous mode, retried 3 times")
            return ""

        # Non-anonymous mode: First use token pool to get backup token
        token_pool = get_token_pool()
        if token_pool:
            token = token_pool.get_next_token()
            if token:
                self.logger.debug(f"Get token from token pool: {token[:20]}...")
                return token

        # If token pool is empty or no available token, use configured AUTH_TOKEN
        if settings.AUTH_TOKEN and settings.AUTH_TOKEN != "sk-your-api-key":
            self.logger.debug(f"Using configured AUTH_TOKEN")
            return settings.AUTH_TOKEN

        self.logger.error("❌ Unable to get valid authentication token")
        return ""
    
    def mark_token_failure(self, token: str, error: Exception = None):
        """Mark token usage failure"""
        token_pool = get_token_pool()
        if token_pool:
            token_pool.mark_token_failure(token, error)

    async def upload_image(self, data_url: str, chat_id: str, token: str, user_id: str) -> Optional[Dict]:
        """Upload base64 encoded image to Z.AI server

        Args:
            data_url: Image data in data:image/xxx;base64,... format
            chat_id: Current conversation ID
            token: Authentication token
            user_id: User ID

        Returns:
            Returns complete file info dictionary on success, None on failure
        """
        if settings.ANONYMOUS_MODE or not data_url.startswith("data:"):
            return None

        try:
            # Parse data URL
            header, encoded = data_url.split(",", 1)
            mime_type = header.split(";")[0].split(":")[1] if ":" in header else "image/jpeg"

            # Decode base64 data
            image_data = base64.b64decode(encoded)
            filename = str(uuid.uuid4())

            self.logger.debug(f"📤 Uploading image: {filename}, size: {len(image_data)} bytes")

            # Build upload request
            upload_url = f"{self.base_url}/api/v1/files/"
            headers = {
                "Accept": "*/*",
                "Accept-Language": "zh-CN,zh;q=0.9",
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "Origin": f"{self.base_url}",
                "Pragma": "no-cache",
                "Referer": f"{self.base_url}/c/{chat_id}",
                "Sec-Ch-Ua": '"Microsoft Edge";v="141", "Not?A_Brand";v="8", "Chromium";v="141"',
                "Sec-Ch-Ua-Mobile": "?0",
                "Sec-Ch-Ua-Platform": '"Windows"',
                "Sec-Fetch-Dest": "empty",
                "Sec-Fetch-Mode": "cors",
                "Sec-Fetch-Site": "same-origin",
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36 Edg/141.0.0.0",
                "Authorization": f"Bearer {token}",
            }

            # Get proxy configuration
            proxies = self._get_proxy_config()

            # Upload file using httpx
            async with httpx.AsyncClient(timeout=30.0, proxy=proxies) as client:
                files = {
                    "file": (filename, image_data, mime_type)
                }
                response = await client.post(upload_url, files=files, headers=headers)

                if response.status_code == 200:
                    result = response.json()
                    file_id = result.get("id")
                    file_name = result.get("filename")
                    file_size = len(image_data)

                    self.logger.info(f"✅ Image upload successful: {file_id}_{file_name}")

                    # Return file info in Z.AI format
                    current_timestamp = int(time.time())
                    return {
                        "type": "image",
                        "file": {
                            "id": file_id,
                            "user_id": user_id,
                            "hash": None,
                            "filename": file_name,
                            "data": {},
                            "meta": {
                                "name": file_name,
                                "content_type": mime_type,
                                "size": file_size,
                                "data": {},
                            },
                            "created_at": current_timestamp,
                            "updated_at": current_timestamp
                        },
                        "id": file_id,
                        "url": f"/api/v1/files/{file_id}/content",
                        "name": file_name,
                        "status": "uploaded",
                        "size": file_size,
                        "error": "",
                        "itemId": str(uuid.uuid4()),
                        "media": "image"
                    }
                else:
                    self.logger.error(f"❌ Image upload failed: {response.status_code} - {response.text}")
                    return None

        except Exception as e:
            self.logger.error(f"❌ Image upload exception: {e}")
            return None

    async def transform_request(self, request: OpenAIRequest) -> Dict[str, Any]:
        """Transform OpenAI request to Z.AI format"""
        self.logger.info(f"🔄 Transform OpenAI request to Z.AI format: {request.model}")

        # Get authentication token
        token = await self.get_token()
        user_id = _extract_user_id_from_token(token)

        # Generate chat_id (for image upload)
        chat_id = generate_uuid()

        # Process message format - Z.AI uses separate files field to pass images
        messages = []
        files = []  # Store uploaded image file info

        for msg in request.messages:
            if isinstance(msg.content, str):
                # Plain text message
                messages.append({
                    "role": msg.role,
                    "content": msg.content
                })
            elif isinstance(msg.content, list):
                # Multimodal content: separate text and images
                text_parts = []
                image_parts = []  # Store image references

                for part in msg.content:
                    if hasattr(part, 'type'):
                        if part.type == 'text' and hasattr(part, 'text'):
                            # Text part
                            text_parts.append(part.text or '')
                        elif part.type == 'image_url' and hasattr(part, 'image_url'):
                            # Image part - extract and upload
                            image_url = None
                            if hasattr(part.image_url, 'url'):
                                image_url = part.image_url.url
                            elif isinstance(part.image_url, dict) and 'url' in part.image_url:
                                image_url = part.image_url['url']

                            if image_url:
                                self.logger.debug(f"✅ Image detected: {image_url[:50]}...")

                                # If it's a base64 encoded image, upload and add to files array
                                if image_url.startswith("data:") and not settings.ANONYMOUS_MODE:
                                    self.logger.info(f"🔄 Upload base64 image to Z.AI server")
                                    file_info = await self.upload_image(image_url, chat_id, token, user_id)

                                    if file_info:
                                        files.append(file_info)
                                        self.logger.info(f"✅ Image added to files array")

                                        # Keep image reference in message
                                        image_ref = f"{file_info['id']}_{file_info['name']}"
                                        image_parts.append({
                                            "type": "image_url",
                                            "image_url": {
                                                "url": image_ref
                                            }
                                        })
                                        self.logger.debug(f"📎 Image reference: {image_ref}")
                                    else:
                                        # Upload failed, add error message
                                        self.logger.warning(f"⚠️ Image upload failed")
                                        text_parts.append("[System message: Image upload failed]")
                                else:
                                    # Non-base64 image or anonymous mode, use original URL directly
                                    if not settings.ANONYMOUS_MODE:
                                        self.logger.warning(f"⚠️ Non-base64 image or anonymous mode, keeping original URL")
                                    image_parts.append({
                                        "type": "image_url",
                                        "image_url": {"url": image_url}
                                    })
                    elif isinstance(part, dict):
                        # Direct dictionary format content
                        if part.get('type') == 'text':
                            text_parts.append(part.get('text', ''))
                        elif part.get('type') == 'image_url':
                            image_url = part.get('image_url', {}).get('url', '')
                            if image_url:
                                self.logger.debug(f"✅ Image detected: {image_url[:50]}...")

                                # If it's a base64 encoded image, upload and add to files array
                                if image_url.startswith("data:") and not settings.ANONYMOUS_MODE:
                                    self.logger.info(f"🔄 Upload base64 image to Z.AI server")
                                    file_info = await self.upload_image(image_url, chat_id, token, user_id)

                                    if file_info:
                                        files.append(file_info)
                                        self.logger.info(f"✅ Image added to files array")

                                        # Keep image reference in message
                                        image_ref = f"{file_info['id']}_{file_info['name']}"
                                        image_parts.append({
                                            "type": "image_url",
                                            "image_url": {
                                                "url": image_ref
                                            }
                                        })
                                        self.logger.debug(f"📎 Image reference: {image_ref}")
                                    else:
                                        # Upload failed, add error message
                                        self.logger.warning(f"⚠️ Image upload failed")
                                        text_parts.append("[System message: Image upload failed]")
                                else:
                                    # Non-base64 image or anonymous mode
                                    if not settings.ANONYMOUS_MODE:
                                        self.logger.warning(f"⚠️ Non-base64 image or anonymous mode, keeping original URL")
                                    image_parts.append({
                                        "type": "image_url",
                                        "image_url": {"url": image_url}
                                    })
                    elif isinstance(part, str):
                        # Plain string part
                        text_parts.append(part)

                # Build multimodal message content
                message_content = []

                # Add text parts
                combined_text = " ".join(text_parts).strip()
                if combined_text:
                    message_content.append({
                        "type": "text",
                        "text": combined_text
                    })

                # Add image parts (keep image references in message)
                message_content.extend(image_parts)

                # Only add message when there is content
                if message_content:
                    messages.append({
                        "role": msg.role,
                        "content": message_content  # ✅ Multimodal content array
                    })
        
        # Determine model characteristics of the request
        # Extract last user message text for signing
        last_user_text = ""
        for m in reversed(messages):
            if m.get("role") == "user":
                content = m.get("content")
                if isinstance(content, str):
                    # Plain text message
                    last_user_text = content
                    break
                elif isinstance(content, list):
                    # Multimodal message: only extract text parts for signing
                    texts = [p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text"]
                    last_user_text = " ".join([t for t in texts if t]).strip()
                    break
        requested_model = request.model
        is_thinking = "-thinking" in requested_model.casefold()
        is_search = "-search" in requested_model.casefold()
        is_advanced_search = requested_model == settings.GLM46_ADVANCED_SEARCH_MODEL
        is_air = "-air" in requested_model.casefold()

        # Get upstream model ID
        upstream_model_id = self.model_mapping.get(requested_model, "0727-360B-API")

        # ⚠️ Important: Handle tool calls before building body!
        # Handle tool support - using prompt injection method
        if settings.TOOL_SUPPORT and not is_thinking and request.tools:
            tool_choice = getattr(request, 'tool_choice', 'auto') or 'auto'
            messages = process_messages_with_tools(
                messages=messages,
                tools=request.tools,
                tool_choice=tool_choice
            )
            self.logger.info(f"🔧 Tool calls injected via prompt: {len(request.tools)} tools")

        # Build MCP server list
        mcp_servers = []
        if is_advanced_search:
            mcp_servers.append("advanced-search")
            self.logger.info("🔍 Advanced search model detected, adding advanced-search MCP server")

        # Build upstream request body
        body = {
            "stream": True,  # Always use streaming
            "model": upstream_model_id,
            "messages": messages,  # ✅ messages already contain tool prompts
            "signature_prompt": last_user_text,  # Last user message for signing
            "files": files,  # Image files array
            "params": {},
            "features": {
                "image_generation": False,
                "web_search": is_search or is_advanced_search,
                "auto_web_search": is_search or is_advanced_search,
                "preview_mode": is_search or is_advanced_search,
                "flags": [],
                "features": [
                    {
                        "type": "mcp",
                        "server": "vibe-coding",
                        "status": "hidden"
                    },
                    {
                        "type": "mcp",
                        "server": "ppt-maker",
                        "status": "hidden"
                    },
                    {
                        "type": "mcp",
                        "server": "image-search",
                        "status": "hidden"
                    },
                    {
                        "type": "mcp",
                        "server": "deep-research",
                        "status": "hidden"
                    },
                    {
                        "type": "tool_selector",
                        "server": "tool_selector",
                        "status": "hidden"
                    },
                    {
                        "type": "mcp",
                        "server": "advanced-search",
                        "status": "hidden"
                    }
                ],
                "enable_thinking": is_thinking,
            },
            "background_tasks": {
                "title_generation": False,
                "tags_generation": False,
            },
            "mcp_servers": mcp_servers,
            "variables": {
                "{{USER_NAME}}": "Guest",
                "{{USER_LOCATION}}": "Unknown",
                "{{CURRENT_DATETIME}}": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "{{CURRENT_DATE}}": datetime.now().strftime("%Y-%m-%d"),
                "{{CURRENT_TIME}}": datetime.now().strftime("%H:%M:%S"),
                "{{CURRENT_WEEKDAY}}": datetime.now().strftime("%A"),
                "{{CURRENT_TIMEZONE}}": "Asia/Shanghai",
                "{{USER_LANGUAGE}}": "zh-CN",
            },
            "model_item": {
                "id": upstream_model_id,
                "name": requested_model,
                "owned_by": "z.ai"
            },
            "chat_id": chat_id,
            "id": generate_uuid(),
        }

        # Don't pass tools to upstream, use prompt engineering approach
        body["tools"] = None
        
        # Handle other parameters
        if request.temperature is not None:
            body["params"]["temperature"] = request.temperature
        if request.max_tokens is not None:
            body["params"]["max_tokens"] = request.max_tokens
        
        # Dual-layer HMAC signing metadata and header
        user_id = _extract_user_id_from_token(token)
        timestamp_ms = int(time.time() * 1000)
        request_id = generate_uuid()
        fe_version = get_latest_fe_version()
        try:
            signing_metadata = f"requestId,{request_id},timestamp,{timestamp_ms},user_id,{user_id}"
            prompt_for_signature = last_user_text or ""
            signature_result = generate_signature(
                e=signing_metadata,
                t=prompt_for_signature,
                s=timestamp_ms,
            )
            signature = signature_result["signature"]
            logger.debug(f"[Z.AI] Signature generated successfully: {signature[:16]}... (user_id={user_id}, request_id={request_id})")
        except Exception as e:
            logger.error(f"[Z.AI] Signature generation failed: {e}")
            signature = ""

        # Build request headers
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "X-FE-Version": fe_version,
            "X-Signature": signature,
        }

        query_params = {
            "timestamp": str(timestamp_ms),
            "requestId": request_id,
            "user_id": user_id,
            "token": token,
            "version": "0.0.1",
            "platform": "web",
            "current_url": f"https://chat.z.ai/c/{chat_id}",
            "pathname": f"/c/{chat_id}",
            "signature_timestamp": str(timestamp_ms),
        }
        signed_url = f"{self.config.api_endpoint}?{urlencode(query_params)}"

        # Log request details for debugging
        logger.debug(f"[Z.AI] Request headers: Authorization=Bearer *****, X-Signature={signature[:16] if signature else '(empty)'}...")
        logger.debug(f"[Z.AI] URL parameters: timestamp={timestamp_ms}, requestId={request_id}, user_id={user_id}")
        
        # Store current token for error handling
        self._current_token = token

        return {
            "url": signed_url,
            "headers": headers,
            "body": body,
            "token": token,
            "chat_id": chat_id,
            "model": requested_model
        }
    
    async def chat_completion(
        self,
        request: OpenAIRequest,
        **kwargs
    ) -> Union[Dict[str, Any], AsyncGenerator[str, None]]:
        """Chat completion interface"""
        self.log_request(request)

        try:
            # Transform request
            transformed = await self.transform_request(request)

            # Return response based on request type
            if request.stream:
                # Streaming response
                return self._create_stream_response(request, transformed)
            else:
                # Get proxy configuration
                proxies = self._get_proxy_config()

                # Non-streaming response
                async with httpx.AsyncClient(timeout=30.0, proxy=proxies) as client:
                    response = await client.post(
                        transformed["url"],
                        headers=transformed["headers"],
                        json=transformed["body"]
                    )

                    if not response.is_success:
                        error_msg = f"Z.AI API error: {response.status_code}"
                        self.log_response(False, error_msg)
                        return self.handle_error(Exception(error_msg))

                    return await self.transform_response(response, request, transformed)

        except Exception as e:
            self.log_response(False, str(e))
            return self.handle_error(e, "Request processing")

    
    async def _create_stream_response(
        self,
        request: OpenAIRequest,
        transformed: Dict[str, Any]
    ) -> AsyncGenerator[str, None]:

        current_token = transformed.get("token", "")
        try:
            # Get proxy configuration
            proxies = self._get_proxy_config()

            async with httpx.AsyncClient(
                timeout=60.0,
                http2=True,
                proxy=proxies,
            ) as client:
                self.logger.info(f"🎯 Sending request to Z.AI: {transformed['url']}")
                # self.logger.info(f"📦 Request body model: {transformed['body']['model']}")
                # self.logger.info(f"📦 Request body messages: {json.dumps(transformed['body']['messages'], ensure_ascii=False)}")
                
                # Send request to Z.AI
                async with client.stream(
                    "POST",
                    transformed["url"],
                    json=transformed["body"],
                    headers=transformed["headers"],
                ) as response:
                    if response.status_code != 200:
                        self.logger.error(f"❌ Upstream returned error: {response.status_code}")
                        error_text = await response.aread()
                        error_msg = error_text.decode('utf-8', errors='ignore')
                        if error_msg:
                            self.logger.error(f"❌ Error details: {error_msg}")

                        # Special handling for 405 status code (WAF blocking)
                        if response.status_code == 405:
                            self.logger.error(f"🚫 Request blocked by upstream WAF, possible request headers or signature anomaly, please try again later...")
                            error_response = {
                                "error": {
                                    "message": "Request blocked by upstream WAF (405 Method Not Allowed), possible request headers or signature anomaly, please try again later...",
                                    "type": "waf_blocked",
                                    "code": 405
                                }
                            }
                        else:
                            error_response = {
                                "error": {
                                    "message": f"Upstream error: {response.status_code}",
                                    "type": "upstream_error",
                                    "code": response.status_code
                                }
                            }
                        yield f"data: {json.dumps(error_response)}\n\n"
                        yield "data: [DONE]\n\n"
                        return

                    if current_token and not settings.ANONYMOUS_MODE:
                        token_pool = get_token_pool()
                        if token_pool:
                            token_pool.mark_token_success(current_token)

                    chat_id = transformed["chat_id"]
                    model = transformed["model"]
                    async for chunk in self._handle_stream_response(response, chat_id, model, request, transformed):
                        yield chunk
                    return
        except Exception as e:
            self.logger.error(f"❌ Stream processing error: {e}")
            import traceback
            self.logger.error(traceback.format_exc())
            if current_token and not settings.ANONYMOUS_MODE:
                self.mark_token_failure(current_token, e)
            error_response = {
                "error": {
                    "message": str(e),
                    "type": "stream_error"
                }
            }
            yield f"data: {json.dumps(error_response)}\n\n"
            yield "data: [DONE]\n\n"
            return

    async def transform_response(
        self, 
        response: httpx.Response, 
        request: OpenAIRequest,
        transformed: Dict[str, Any]
    ) -> Union[Dict[str, Any], AsyncGenerator[str, None]]:
        """Transform Z.AI response to OpenAI format"""
        chat_id = transformed["chat_id"]
        model = transformed["model"]
        
        if request.stream:
            return self._handle_stream_response(response, chat_id, model, request, transformed)
        else:
            return await self._handle_non_stream_response(response, chat_id, model)
    
    async def _handle_stream_response(
        self,
        response: httpx.Response,
        chat_id: str,
        model: str,
        request: OpenAIRequest,
        transformed: Dict[str, Any]
    ) -> AsyncGenerator[str, None]:
        """Handle Z.AI streaming response"""
        self.logger.info(f"✅ Z.AI response successful, starting to process SSE stream")

        # Check if tool calls are enabled (by checking original request)
        has_tools = settings.TOOL_SUPPORT and request.tools is not None and len(request.tools) > 0

        # Accumulated content buffer for extracting tool calls
        buffered_content = ""
        has_sent_role = False

        # Processing state
        has_thinking = False
        thinking_signature = None

        # Process SSE stream
        buffer = ""
        line_count = 0
        self.logger.debug("📡 Starting to receive SSE stream data...")

        try:
            async for line in response.aiter_lines():
                line_count += 1
                if not line:
                    continue

                # Accumulate to buffer to process complete data lines
                buffer += line + "\n"

                # Check if there are complete data lines
                while "\n" in buffer:
                    current_line, buffer = buffer.split("\n", 1)
                    if not current_line.strip():
                        continue

                    if current_line.startswith("data:"):
                        chunk_str = current_line[5:].strip()
                        if not chunk_str or chunk_str == "[DONE]":
                            if chunk_str == "[DONE]":
                                yield "data: [DONE]\n\n"
                            continue

                        self.logger.debug(f"📦 Parsing data chunk: {chunk_str[:1000]}..." if len(chunk_str) > 1000 else f"📦 Parsing data chunk: {chunk_str}")

                        try:
                            chunk = json.loads(chunk_str)

                            if chunk.get("type") == "chat:completion":
                                data = chunk.get("data", {})
                                phase = data.get("phase")

                                # Log each phase (only when phase changes)
                                if phase and phase != getattr(self, '_last_phase', None):
                                    self.logger.info(f"📈 SSE Phase: {phase}")
                                    self._last_phase = phase

                                # Handle thinking content
                                if phase == "thinking":
                                    if not has_thinking:
                                        has_thinking = True
                                        # Send initial role
                                        role_chunk = self.create_openai_chunk(
                                            chat_id,
                                            model,
                                            {"role": "assistant"}
                                        )
                                        yield await self.format_sse_chunk(role_chunk)

                                    delta_content = data.get("delta_content", "")
                                    if delta_content:
                                        # Handle thinking content format
                                        if delta_content.startswith("<details"):
                                            content = (
                                                delta_content.split("</summary>\n>")[-1].strip()
                                                if "</summary>\n>" in delta_content
                                                else delta_content
                                            )
                                        else:
                                            content = delta_content

                                        thinking_chunk = self.create_openai_chunk(
                                            chat_id,
                                            model,
                                            {
                                                "role": "assistant",
                                                "reasoning_content": content
                                            }
                                        )
                                        yield await self.format_sse_chunk(thinking_chunk)

                                # Handle answer content
                                elif phase == "answer":
                                    delta_content = data.get("delta_content", "")
                                    edit_content = data.get("edit_content", "")

                                    # Accumulate content (for tool call extraction)
                                    if delta_content:
                                        buffered_content += delta_content
                                    elif edit_content:
                                        buffered_content = edit_content

                                    # If contains usage, indicates streaming end
                                    if data.get("usage"):
                                        usage = data["usage"]
                                        self.logger.info(f"📦 Response complete - Usage statistics: {json.dumps(usage)}")

                                        # Try to extract tool_calls from buffer
                                        tool_calls = None

                                        if has_tools:
                                            tool_calls, _ = parse_and_extract_tool_calls(buffered_content)

                                        if tool_calls:
                                            # Tool calls found
                                            self.logger.info(f"🔧 Extracted {len(tool_calls)} tool calls from response")

                                            if not has_sent_role:
                                                role_chunk = self.create_openai_chunk(
                                                    chat_id,
                                                    model,
                                                    {"role": "assistant"}
                                                )
                                                yield await self.format_sse_chunk(role_chunk)
                                                has_sent_role = True

                                            # Send tool calls
                                            for idx, tc in enumerate(tool_calls):
                                                tool_chunk = self.create_openai_chunk(
                                                    chat_id,
                                                    model,
                                                    {
                                                        "role": "assistant",
                                                        "tool_calls": [{
                                                            "index": idx,
                                                            "id": tc.get("id", f"call_{idx}"),
                                                            "type": "function",
                                                            "function": {
                                                                "name": tc.get("function", {}).get("name", ""),
                                                                "arguments": tc.get("function", {}).get("arguments", "")
                                                            }
                                                        }]
                                                    }
                                                )
                                                yield await self.format_sse_chunk(tool_chunk)

                                            # Send completion chunk
                                            finish_chunk = self.create_openai_chunk(
                                                chat_id,
                                                model,
                                                {"role": "assistant"},
                                                "tool_calls"
                                            )
                                            finish_chunk["usage"] = usage
                                            yield await self.format_sse_chunk(finish_chunk)
                                            yield "data: [DONE]\n\n"

                                        else:
                                            # No tool calls, streaming content has already been sent in incremental output above
                                            # Here only need to send finish chunk, don't send content again
                                            if not has_sent_role and not has_thinking:
                                                role_chunk = self.create_openai_chunk(
                                                    chat_id,
                                                    model,
                                                    {"role": "assistant"}
                                                )
                                                yield await self.format_sse_chunk(role_chunk)
                                                has_sent_role = True

                                            finish_chunk = self.create_openai_chunk(
                                                chat_id,
                                                model,
                                                {"role": "assistant", "content": ""},
                                                "stop"
                                            )
                                            finish_chunk["usage"] = usage
                                            yield await self.format_sse_chunk(finish_chunk)
                                            yield "data: [DONE]\n\n"
                                    else:
                                        # During streaming process, output answer content (show even if there are tool calls)
                                        # Handle thinking end and answer start
                                        if edit_content and "</details>\n" in edit_content:
                                            if has_thinking:
                                                # Send thinking signature
                                                thinking_signature = str(int(time.time() * 1000))
                                                sig_chunk = self.create_openai_chunk(
                                                    chat_id,
                                                    model,
                                                    {
                                                        "role": "assistant",
                                                        "thinking": {
                                                            "content": "",
                                                            "signature": thinking_signature,
                                                        }
                                                    }
                                                )
                                                yield await self.format_sse_chunk(sig_chunk)

                                            # Extract answer content
                                            content_after = edit_content.split("</details>\n")[-1]
                                            if content_after:
                                                content_chunk = self.create_openai_chunk(
                                                    chat_id,
                                                    model,
                                                    {
                                                        "role": "assistant",
                                                        "content": content_after
                                                    }
                                                )
                                                yield await self.format_sse_chunk(content_chunk)

                                        # Handle incremental content
                                        elif delta_content:
                                            if not has_sent_role and not has_thinking:
                                                role_chunk = self.create_openai_chunk(
                                                    chat_id,
                                                    model,
                                                    {"role": "assistant"}
                                                )
                                                yield await self.format_sse_chunk(role_chunk)
                                                has_sent_role = True

                                            content_chunk = self.create_openai_chunk(
                                                chat_id,
                                                model,
                                                {
                                                    "role": "assistant",
                                                    "content": delta_content
                                                }
                                            )
                                            output_data = await self.format_sse_chunk(content_chunk)
                                            self.logger.debug(f"➡️ Output content chunk to client: {output_data}")
                                            yield output_data

                        except json.JSONDecodeError as e:
                            self.logger.debug(f"❌ JSON parsing error: {e}, Content: {chunk_str[:1000]}")
                        except Exception as e:
                            self.logger.error(f"❌ Chunk processing error: {e}")

            self.logger.info(f"✅ SSE stream processing complete, processed {line_count} lines of data")

        except Exception as e:
            self.logger.error(f"❌ Streaming response processing error: {e}")
            import traceback
            self.logger.error(traceback.format_exc())
            # Send error end chunk
            yield await self.format_sse_chunk(
                self.create_openai_chunk(chat_id, model, {}, "stop")
            )
            yield "data: [DONE]\n\n"
    
    async def _handle_non_stream_response(
        self, 
        response: httpx.Response, 
        chat_id: str, 
        model: str
    ) -> Dict[str, Any]:
        """Handle non-streaming response

        Note: Upstream always returns in SSE format (transform_request fixed stream=True),
        Therefore need to aggregate data: blocks from aiter_lines(), extract usage, thinking content and answer content,
        and finally produce a one-time OpenAI format response.
        """
        final_content = ""
        reasoning_content = ""
        usage_info: Dict[str, int] = {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
        }

        try:
            async for line in response.aiter_lines():
                if not line:
                    continue

                line = line.strip()

                # Only process SSE lines starting with data:, ignore other lines as errors/JSON
                if not line.startswith("data:"):
                    # Try to parse as error JSON
                    try:
                        maybe_err = json.loads(line)
                        if isinstance(maybe_err, dict) and (
                            "error" in maybe_err or "code" in maybe_err or "message" in maybe_err
                        ):
                            # Unified error handling
                            msg = (
                                (maybe_err.get("error") or {}).get("message")
                                if isinstance(maybe_err.get("error"), dict)
                                else maybe_err.get("message")
                            ) or "Upstream returned error"
                            return self.handle_error(Exception(msg), "API response")
                    except Exception:
                        pass
                    continue

                data_str = line[5:].strip()
                if not data_str or data_str in ("[DONE]", "DONE", "done"):
                    continue

                # Parse SSE data chunk
                try:
                    chunk = json.loads(data_str)
                except json.JSONDecodeError:
                    continue

                if chunk.get("type") != "chat:completion":
                    continue

                data = chunk.get("data", {})
                phase = data.get("phase")
                delta_content = data.get("delta_content", "")
                edit_content = data.get("edit_content", "")

                # Record usage (usually appears in the last chunk, but overwrite each time to keep latest)
                if data.get("usage"):
                    try:
                        usage_info = data["usage"]
                    except Exception:
                        pass

                # Thinking phase aggregation (remove <details><summary>... wrapper headers)
                if phase == "thinking":
                    if delta_content:
                        if delta_content.startswith("<details"):
                            cleaned = (
                                delta_content.split("</summary>\n>")[-1].strip()
                                if "</summary>\n>" in delta_content
                                else delta_content
                            )
                        else:
                            cleaned = delta_content
                        reasoning_content += cleaned

                # Answer phase aggregation
                elif phase == "answer":
                    # When edit_content contains both thinking end marker and answer, extract answer part
                    if edit_content and "</details>\n" in edit_content:
                        content_after = edit_content.split("</details>\n")[-1]
                        if content_after:
                            final_content += content_after
                    elif delta_content:
                        final_content += delta_content

        except Exception as e:
            self.logger.error(f"❌ Non-streaming response processing error: {e}")
            import traceback
            self.logger.error(traceback.format_exc())
            # Return unified error response
            return self.handle_error(e, "Non-streaming aggregation")

        # Clean up and return
        final_content = (final_content or "").strip()
        reasoning_content = (reasoning_content or "").strip()

        # If no answer aggregated but has thinking content, return thinking content as fallback
        if not final_content and reasoning_content:
            final_content = reasoning_content

        # Return standard response with reasoning content (won't carry if no reasoning)
        return self.create_openai_response_with_reasoning(
            chat_id,
            model,
            final_content,
            reasoning_content,
            usage_info,
        )
