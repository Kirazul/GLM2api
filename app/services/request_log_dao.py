"""
Request Log Data Access Layer (DAO)
Provides CRUD operations and query functionality for request logs
"""
import aiosqlite
import sqlite3
from typing import List, Dict, Optional
from datetime import datetime, timedelta
from contextlib import asynccontextmanager
import os

from app.models.request_log import SQL_CREATE_REQUEST_LOGS_TABLE, DB_PATH
from app.utils.logger import logger


class RequestLogDAO:
    """Request log data access object"""

    def __init__(self, db_path: str = DB_PATH):
        """Initialize DAO"""
        self.db_path = db_path
        self._ensure_db_directory()
        self._init_db()

    def _ensure_db_directory(self):
        """Ensure database directory exists"""
        db_dir = os.path.dirname(self.db_path)
        if db_dir and not os.path.exists(db_dir):
            os.makedirs(db_dir, exist_ok=True)

    def _init_db(self):
        """Initialize database tables"""
        try:
            conn = sqlite3.connect(self.db_path)
            conn.executescript(SQL_CREATE_REQUEST_LOGS_TABLE)
            conn.commit()
            conn.close()
            logger.debug("Request log table initialized successfully")
        except Exception as e:
            logger.error(f"Failed to initialize request log table: {e}")

    @asynccontextmanager
    async def get_connection(self):
        """Get async database connection"""
        conn = await aiosqlite.connect(self.db_path)
        conn.row_factory = aiosqlite.Row
        try:
            yield conn
        finally:
            await conn.close()

    async def add_log(
        self,
        provider: str,
        model: str,
        success: bool,
        duration: float = 0.0,
        first_token_time: float = 0.0,
        input_tokens: int = 0,
        output_tokens: int = 0,
        error_message: str = None
    ) -> int:
        """
        Add request log

        Args:
            provider: Provider name
            model: Model name
            success: Whether successful
            duration: Total duration (seconds)
            first_token_time: First token delay (seconds)
            input_tokens: Input token count
            output_tokens: Output token count
            error_message: Error message

        Returns:
            Log ID
        """
        total_tokens = input_tokens + output_tokens

        async with self.get_connection() as conn:
            cursor = await conn.execute(
                """
                INSERT INTO request_logs
                (provider, model, success, duration, first_token_time,
                 input_tokens, output_tokens, total_tokens, error_message)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (provider, model, success, duration, first_token_time,
                 input_tokens, output_tokens, total_tokens, error_message)
            )
            await conn.commit()
            return cursor.lastrowid

    async def get_recent_logs(
        self,
        limit: int = 100,
        provider: str = None,
        model: str = None,
        success: bool = None
    ) -> List[Dict]:
        """
        Get recent request logs

        Args:
            limit: Return count limit
            provider: Filter by provider
            model: Filter by model
            success: Filter by success/failure status

        Returns:
            Log list
        """
        query = "SELECT * FROM request_logs WHERE 1=1"
        params = []

        if provider:
            query += " AND provider = ?"
            params.append(provider)

        if model:
            query += " AND model = ?"
            params.append(model)

        if success is not None:
            query += " AND success = ?"
            params.append(success)

        query += " ORDER BY timestamp DESC LIMIT ?"
        params.append(limit)

        async with self.get_connection() as conn:
            cursor = await conn.execute(query, params)
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]

    async def get_logs_by_time_range(
        self,
        start_time: datetime,
        end_time: datetime,
        provider: str = None,
        model: str = None
    ) -> List[Dict]:
        """
        Get logs by time range

        Args:
            start_time: Start time
            end_time: End time
            provider: Filter by provider
            model: Filter by model

        Returns:
            Log list
        """
        query = "SELECT * FROM request_logs WHERE timestamp BETWEEN ? AND ?"
        params = [start_time.isoformat(), end_time.isoformat()]

        if provider:
            query += " AND provider = ?"
            params.append(provider)

        if model:
            query += " AND model = ?"
            params.append(model)

        query += " ORDER BY timestamp DESC"

        async with self.get_connection() as conn:
            cursor = await conn.execute(query, params)
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]

    async def get_model_stats_from_db(self, hours: int = 24) -> Dict:
        """
        Get model statistics from database (last N hours)

        Args:
            hours: Number of hours

        Returns:
            Model statistics data
        """
        start_time = datetime.now() - timedelta(hours=hours)

        async with self.get_connection() as conn:
            cursor = await conn.execute(
                """
                SELECT
                    model,
                    COUNT(*) as total,
                    SUM(CASE WHEN success = 1 THEN 1 ELSE 0 END) as success,
                    SUM(CASE WHEN success = 0 THEN 1 ELSE 0 END) as failed,
                    SUM(input_tokens) as input_tokens,
                    SUM(output_tokens) as output_tokens,
                    SUM(total_tokens) as total_tokens,
                    AVG(duration) as avg_duration,
                    AVG(first_token_time) as avg_first_token_time
                FROM request_logs
                WHERE timestamp >= ?
                GROUP BY model
                ORDER BY total DESC
                """,
                (start_time.isoformat(),)
            )
            rows = await cursor.fetchall()

            result = {}
            for row in rows:
                model = row['model']
                result[model] = {
                    'total': row['total'],
                    'success': row['success'],
                    'failed': row['failed'],
                    'input_tokens': row['input_tokens'] or 0,
                    'output_tokens': row['output_tokens'] or 0,
                    'total_tokens': row['total_tokens'] or 0,
                    'avg_duration': round(row['avg_duration'] or 0, 2),
                    'avg_first_token_time': round(row['avg_first_token_time'] or 0, 2),
                    'success_rate': round((row['success'] / row['total'] * 100) if row['total'] > 0 else 0, 1)
                }

            return result

    async def delete_old_logs(self, days: int = 30) -> int:
        """
        Delete old logs

        Args:
            days: Days to retain

        Returns:
            Number of deleted records
        """
        cutoff_time = datetime.now() - timedelta(days=days)

        async with self.get_connection() as conn:
            cursor = await conn.execute(
                "DELETE FROM request_logs WHERE timestamp < ?",
                (cutoff_time.isoformat(),)
            )
            await conn.commit()
            return cursor.rowcount


# Global singleton instance
_request_log_dao: Optional[RequestLogDAO] = None


def get_request_log_dao() -> RequestLogDAO:
    """
    Get request log DAO singleton

    Returns:
        RequestLogDAO instance
    """
    global _request_log_dao
    if _request_log_dao is None:
        _request_log_dao = RequestLogDAO()
    return _request_log_dao


def init_request_log_dao():
    """Initialize request log DAO"""
    global _request_log_dao
    _request_log_dao = RequestLogDAO()
    return _request_log_dao
