#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
系统设置API路由

管理系统配置
"""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from log_manager import get_logger
from pathlib import Path

logger = get_logger('api.settings', 'api.log')

router = APIRouter()


@router.get("")
async def get_settings():
    """
    获取系统设置
    
    返回当前的系统配置
    """
    try:
        logger.info("📋 获取系统设置")
        from config import Config
        
        # 返回当前配置
        settings = {
            "api_id": getattr(Config, 'API_ID', ''),
            "api_hash": getattr(Config, 'API_HASH', ''),
            "bot_token": getattr(Config, 'BOT_TOKEN', ''),
            "phone_number": getattr(Config, 'PHONE_NUMBER', ''),
            "admin_user_ids": getattr(Config, 'ADMIN_USER_IDS', ''),
            "enable_log_cleanup": getattr(Config, 'ENABLE_LOG_CLEANUP', False),
            "log_retention_days": getattr(Config, 'LOG_RETENTION_DAYS', '30'),
            "log_cleanup_time": getattr(Config, 'LOG_CLEANUP_TIME', '02:00'),
            "max_log_size": getattr(Config, 'MAX_LOG_SIZE', '100'),
            "public_base_url": getattr(Config, 'PUBLIC_BASE_URL', ''),
            "resource_cache_max_gb": getattr(Config, 'RESOURCE_CACHE_MAX_GB', 100),
            "public_resource_ttl_days": getattr(Config, 'PUBLIC_RESOURCE_TTL_DAYS', 7),
        }
        
        logger.info("✅ 系统设置获取成功")
        return JSONResponse(content={
            "success": True,
            "config": settings
        })
    except Exception as e:
        logger.error(f"❌ 获取设置失败: {e}")
        return JSONResponse(content={
            "success": False,
            "message": f"获取设置失败: {str(e)}"
        }, status_code=500)


@router.post("")
async def save_settings(request: Request):
    """
    保存系统设置
    
    更新 config/app.config 文件并重新加载配置
    """
    try:
        data = await request.json()
        logger.info("💾 开始保存系统设置...")
        
        # 记录主要配置项的变更
        config_changes = []
        if data.get('api_id'):
            config_changes.append(f"API_ID: {'已设置' if data.get('api_id') else '未设置'}")
        if data.get('phone_number'):
            config_changes.append(f"Phone: {data.get('phone_number')}")
        logger.info(f"📝 配置变更: {', '.join(config_changes)}")
        
        if 'public_base_url' in data:
            public_base_url = str(data.get('public_base_url') or '').strip().rstrip('/')
            if public_base_url and not public_base_url.lower().startswith(("http://", "https://")):
                return JSONResponse(
                    content={"success": False, "message": "公开访问地址必须使用 http:// 或 https://"},
                    status_code=400,
                )
            data['public_base_url'] = public_base_url
        if 'resource_cache_max_gb' in data:
            try:
                if float(data['resource_cache_max_gb']) <= 0:
                    raise ValueError
            except (TypeError, ValueError):
                return JSONResponse(
                    content={"success": False, "message": "缓存容量必须大于 0 GB"},
                    status_code=400,
                )
        if 'public_resource_ttl_days' in data:
            try:
                ttl_days = int(data['public_resource_ttl_days'])
                if ttl_days < 1 or ttl_days > 3650:
                    raise ValueError
            except (TypeError, ValueError):
                return JSONResponse(
                    content={"success": False, "message": "公开资源有效期必须为 1 至 3650 天"},
                    status_code=400,
                )
            data['public_resource_ttl_days'] = ttl_days

        key_map = {
            'api_id': 'API_ID', 'api_hash': 'API_HASH', 'bot_token': 'BOT_TOKEN',
            'phone_number': 'PHONE_NUMBER', 'admin_user_ids': 'ADMIN_USER_IDS',
            'enable_log_cleanup': 'ENABLE_LOG_CLEANUP',
            'log_retention_days': 'LOG_RETENTION_DAYS',
            'log_cleanup_time': 'LOG_CLEANUP_TIME', 'max_log_size': 'MAX_LOG_SIZE',
            'public_base_url': 'PUBLIC_BASE_URL',
            'resource_cache_max_gb': 'RESOURCE_CACHE_MAX_GB',
            'public_resource_ttl_days': 'PUBLIC_RESOURCE_TTL_DAYS',
        }
        updates = {}
        for request_key, config_key in key_map.items():
            if request_key not in data:
                continue
            value = data[request_key]
            if isinstance(value, bool):
                value = str(value).lower()
            updates[config_key] = str(value)

        from config import PROJECT_ROOT

        config_dir = PROJECT_ROOT / 'config'
        config_dir.mkdir(exist_ok=True)
        config_file = config_dir / 'app.config'
        lines = config_file.read_text(encoding='utf-8').splitlines() if config_file.exists() else []
        seen = set()
        for index, line in enumerate(lines):
            stripped = line.strip()
            if not stripped or stripped.startswith('#') or '=' not in stripped:
                continue
            key = stripped.split('=', 1)[0].strip()
            if key in updates:
                lines[index] = f"{key}={updates[key]}"
                seen.add(key)
        if updates.keys() - seen:
            if lines and lines[-1]:
                lines.append('')
            lines.append('# 消息投递配置')
            lines.extend(f"{key}={updates[key]}" for key in updates.keys() - seen)
        config_file.write_text("\n".join(lines) + "\n", encoding='utf-8')
        
        logger.info(f"💾 配置已保存到: {config_file}")
        
        # 重新加载配置
        from config import Config
        Config.reload()
        
        return JSONResponse(content={
            "success": True,
            "message": "设置保存成功！"
        })
    except Exception as e:
        logger.error(f"❌ 保存设置失败: {e}", exc_info=True)
        return JSONResponse(content={
            "success": False,
            "message": f"保存设置失败: {str(e)}"
        }, status_code=500)
