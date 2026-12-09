"""本地订单与通知事件持久化（SQLite）。

生产环境应替换为真实的订单库；这里用 SQLite 保证幂等和重启不丢单。
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
DB_PATH = Path(os.getenv("FLYHUNTER_DB", str(PROJECT_ROOT / "flyhunter_orders.db")))

SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
    out_trade_no TEXT PRIMARY KEY,
    amount       TEXT NOT NULL,
    subject      TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'CREATED',
    trade_no     TEXT,
    buyer_id     TEXT,
    created_at   TEXT NOT NULL,
    paid_at      TEXT,
    refund_status TEXT NOT NULL DEFAULT 'NONE',
    refund_amount TEXT,
    out_request_no TEXT,
    refunded_at  TEXT
);
CREATE TABLE IF NOT EXISTS notify_events (
    notify_id    TEXT PRIMARY KEY,
    out_trade_no TEXT,
    trade_no     TEXT,
    trade_status TEXT,
    raw_params   TEXT,
    created_at   TEXT NOT NULL
);
"""

# 老库平滑迁移：补齐退款相关列
_MISSING_COLUMNS = {
    "refund_status": "TEXT NOT NULL DEFAULT 'NONE'",
    "refund_amount": "TEXT",
    "out_request_no": "TEXT",
    "refunded_at": "TEXT",
}


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db() -> None:
    with _conn() as conn:
        conn.executescript(SCHEMA)
        existing = {row[1] for row in conn.execute("PRAGMA table_info(orders)").fetchall()}
        for col, ddl in _MISSING_COLUMNS.items():
            if col not in existing:
                conn.execute(f"ALTER TABLE orders ADD COLUMN {col} {ddl}")


def create_order(out_trade_no: str, amount: str, subject: str) -> dict:
    init_db()
    with _conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO orders (out_trade_no, amount, subject, status, created_at) VALUES (?,?,?,?,?)",
            (out_trade_no, amount, subject, "CREATED", _now()),
        )
    return get_order(out_trade_no)


def get_order(out_trade_no: str) -> dict | None:
    with _conn() as conn:
        row = conn.execute("SELECT * FROM orders WHERE out_trade_no = ?", (out_trade_no,)).fetchone()
    return dict(row) if row else None


def list_orders(limit: int = 50) -> list[dict]:
    with _conn() as conn:
        rows = conn.execute(
            "SELECT * FROM orders ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


def mark_paid(out_trade_no: str, trade_no: str | None, buyer_id: str | None = None) -> bool:
    """幂等标记已支付：只有未支付订单会被更新，返回是否发生了状态变更。"""
    with _conn() as conn:
        cur = conn.execute(
            "UPDATE orders SET status='PAID', trade_no=COALESCE(?, trade_no), "
            "buyer_id=COALESCE(?, buyer_id), paid_at=? WHERE out_trade_no=? AND status<>'PAID'",
            (trade_no, buyer_id, _now(), out_trade_no),
        )
        return cur.rowcount > 0


def set_status(out_trade_no: str, status: str) -> None:
    with _conn() as conn:
        conn.execute("UPDATE orders SET status=? WHERE out_trade_no=? AND status<>'PAID'", (status, out_trade_no))


def save_out_request_no(out_trade_no: str, out_request_no: str) -> None:
    """记录退款请求号；重复退款必须复用同一号码，保证支付宝侧幂等。"""
    with _conn() as conn:
        conn.execute(
            "UPDATE orders SET out_request_no=? WHERE out_trade_no=? AND out_request_no IS NULL",
            (out_request_no, out_trade_no),
        )


def mark_refunded(out_trade_no: str, refund_amount: str, out_request_no: str) -> bool:
    """幂等标记退款成功：仅未退款订单会被更新，返回是否发生状态变更。"""
    with _conn() as conn:
        cur = conn.execute(
            "UPDATE orders SET refund_status='REFUND_SUCCESS', refund_amount=?, "
            "out_request_no=COALESCE(?, out_request_no), refunded_at=? "
            "WHERE out_trade_no=? AND refund_status<>'REFUND_SUCCESS'",
            (refund_amount, out_request_no, _now(), out_trade_no),
        )
        return cur.rowcount > 0


def set_refund_status(out_trade_no: str, status: str) -> None:
    with _conn() as conn:
        conn.execute(
            "UPDATE orders SET refund_status=? WHERE out_trade_no=? AND refund_status<>'REFUND_SUCCESS'",
            (status, out_trade_no),
        )


def record_notify_once(notify_id: str, out_trade_no: str, trade_no: str, trade_status: str, params: dict) -> bool:
    """通知幂等：同一 notify_id 只处理一次，返回是否首次插入。"""
    init_db()
    safe = {k: v for k, v in params.items() if k != "sign"}
    with _conn() as conn:
        cur = conn.execute(
            "INSERT OR IGNORE INTO notify_events (notify_id, out_trade_no, trade_no, trade_status, raw_params, created_at) "
            "VALUES (?,?,?,?,?,?)",
            (notify_id, out_trade_no, trade_no, trade_status, json.dumps(safe, ensure_ascii=False), _now()),
        )
        return cur.rowcount > 0
