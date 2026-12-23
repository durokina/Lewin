import asyncio
from datetime import datetime, timezone
import hashlib
import hmac
import json
import logging
import os
import random
import re
import sqlite3
import time
import uuid
from urllib.parse import parse_qs

from aiohttp import web

from aiogram import BaseMiddleware, Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ChatMemberStatus, ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    CallbackQuery,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    LabeledPrice,
    Message,
    PreCheckoutQuery,
    SuccessfulPayment,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
    TelegramObject,
    WebAppInfo,
)
from game_modules import GAMES, GAME_TITLES

# =====================================================================
# 1. КОНФИГ И НАЗВАНИЕ МАГАЗИНА
# =====================================================================
SHOP_NAME = "LewinShop"
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "").lstrip("@").strip()

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))
PAY_PHONE = os.getenv("PAY_PHONE", "").strip()
CHANNEL_USERNAME = os.getenv("CHANNEL_USERNAME", "").lstrip("@").strip()
CHANNEL_ID = int(os.getenv("CHANNEL_ID", "0")) or None
CHANNEL_URL = f"https://t.me/{CHANNEL_USERNAME}" if CHANNEL_USERNAME else ""
WEBAPP_URL = os.getenv("WEBAPP_URL", "").strip()

DB_PATH = os.getenv("DB_PATH", "bot.db")
MENU_IMAGE_PATH = "menu.png"
KMN_GIF_PATH = "kmn.gif"

# =====================================================================
# 2. ИКСЫ, ШАНСЫ И ЛИМИТЫ
# =====================================================================
MIN_DEPOSIT = 100
MIN_WITHDRAW = 250
MIN_BET = 30
MIN_PVP_BET = 20
DEPOSIT_FEE = 0.10
WITHDRAW_FEE = 0.10

ROULETTE_MULTS = {"red": 1.5, "black": 1.5, "green": 2.0}
ROULETTE_WEIGHTS = {"red": 9, "black": 9, "green": 2}
COLOR_EMOJI = {"red": "🔴", "black": "⚫", "green": "🟢"}
COLOR_NAME = {"red": "Красный", "black": "Чёрный", "green": "Зелёный"}

DICE_SINGLE_MULT = 1.8
MINES_SINGLE_MULT = 1.6
WHEEL_SINGLE_MULTS = [1.2, 1.5, 2.0, 0.5, 2.5, 1.0, 3.0, 0.0]
BLACKJACK_WIN_MULT = 2.0
BLACKJACK_BJ_MULT = 2.5

SLOTS_SYMBOLS = [
    ("🍋", "Сливы", 2.0, 25),
    ("🐒", "Обезьяны", 3.0, 20),
    ("🍇", "Виноград", 2.5, 20),
    ("🔔", "Колокольчик", 4.0, 15),
    ("💎", "Алмаз", 6.0, 12),
    ("7️⃣", "Семёрка", 10.0, 8),
]

ROCKET_MAX = 9.0
ROCKET_STEP = 0.1
ROCKET_TICK = 0.35

UPGRADER_MAX_WIN = 100.000
UPGRADER_EDGE = 0.05

BUCKSHOT_WIN_TARGET = 7
RPS_TIMEOUT = 10
RPS_WIN_TARGET = 5

# =====================================================================
# 3. ОПИСАНИЯ И ПРАВИЛА
# =====================================================================
def get_admin_tag() -> str:
    u = ADMIN_USERNAME.lstrip("@").strip()
    return f"@{u}" if u else "администратору"

def build_rules_text() -> str:
    admin_tag = get_admin_tag()
    return f"""📜 ПОЛЬЗОВАТЕЛЬСКОЕ СОГЛАШЕНИЕ — {SHOP_NAME}

1. Игровые очки выдаются бесплатно и не имеют денежной стоимости.
2. Очки нельзя купить, продать, вывести, передать или обменять на деньги и товары.
3. Приложение не принимает ставки, платежи и денежные вклады; случайные денежные призы не разыгрываются.
4. Игры предназначены только для безопасного развлечения.
5. Запрещено мошенничество и попытки обмана бота.
6. Администрация вправе изменять условия данного соглашения.
7. По вопросам работы приложения обращайтесь к {admin_tag}.

Нажимая «Я согласен с правилами», вы подтверждаете, что ознакомились с ними и согласны."""

INSTRUCTIONS = {
    "roulette": (
        "🎡 <b>РУЛЕТКА</b>\n\n"
        "Выберите цвет: 🔴 красный, ⚫ чёрный или 🟢 зелёный.\n"
        "Колесо крутится по кругу до указателя 🔻.\n\n"
        "• 🔴 Красный: ×1.5\n• ⚫ Чёрный: ×1.5\n• 🟢 Зелёный: ×2"
    ),
    "rocket": (
        "🚀 <b>РАКЕТКА</b>\n\n"
        "Ставка списывается сразу. Ракета летит от 1.0× до 3.0×.\n"
        "Вовремя нажмите <b>СТОП</b>, чтобы забрать выигрыш."
    ),
    "upgrader": (
        "⭕ <b>UPGRADER</b>\n\n"
        "Выберите ставку и желаемую сумму выигрыша до 10000₽.\n"
        "Кольцо апгрейда вращается по кругу до финального сектора."
    ),
    "dice_single": (
        "🎲 <b>КУБИК</b>\n\n"
        "• 📉 Меньше 1–3: <b>×1.8</b>\n"
        "• 📈 Больше 4–6: <b>×1.8</b>"
    ),
    "mines_single": (
        "💣 <b>САПЁР</b>\n\n"
        "Выберите одну из 5 ячеек. В одной спрятана мина 💣, в 4 — 💎.\n"
        "• Открыли 💎 — выигрыш <b>×1.6</b>"
    ),
    "slots": (
        "🎰 <b>СЛОТЫ</b>\n\n"
        "Барабан крутит символы: 🍋 Сливы, 🐒 Обезьяны, 🍇 Виноград, 🔔 Колокольчик, 💎 Алмаз, 7️⃣ Семёрка.\n\n"
        "• 3 одинаковых символа — полная выплата по символу ×2…×10\n"
        "• 2 одинаковых символа — частичная выплата ×1.2…×2.5"
    ),
    "blackjack": (
        "🃏 <b>БЛЭКДЖЕК 21</b>\n\n"
        "Наберите ближе к 21, не перебрав. Натуральный блэкджек с двух карт — <b>×2.5</b>, победа над дилером — <b>×2.0</b>."
    ),
    "wheel": (
        "🎡 <b>КОЛЕСО ФОРТУНЫ</b>\n\n"
        "Вращение по кругу по 8 секторам от ×0 до ×3.0."
    ),
    "rps": (
        "✊✌️✋ <b>КАМЕНЬ • НОЖНИЦЫ • БУМАГА</b>\n\n"
        "Каждый раунд — <b>10 секунд</b> на ход. До 5 побед."
    ),
    "coin": (
        "🪙 <b>ОРЁЛ И РЕШКА</b>\n\n"
        "Случайный игрок загадывает сторону монеты."
    ),
    "buckshot": (
        "🔫 <b>BACK SHOT ROULETTE</b>\n\n"
        "Русская рулетка на двоих. До 7 побед."
    ),
    "pvp_dice": (
        "🎲 <b>КУБИК 1 НА 1</b>\n\n"
        "Оба бросают кубик. Большее число забирает банк."
    ),
    "pvp_oddeven": (
        "🔢 <b>ЧЁТ / НЕЧЕТ</b>\n\n"
        "Выбор чётности числа от 1 до 10. Угадавший забирает банк."
    ),
    "pvp_darts": (
        "🎯 <b>ДАРТС 1 НА 1</b>\n\n"
        "Оба метают дротик от 1 до 10 очков. Больший результат забирает банк."
    ),
    "pvp_bj": (
        "🃏 <b>БЛЭКДЖЕК 1 НА 1</b>\n\n"
        "Оба получают по 2 карты и могут добрать ещё. Ближе к 21 побеждает."
    ),
    "pvp_twodice": (
        "🎲🎲 <b>СУММА КОСТЕЙ 1 НА 1</b>\n\n"
        "Бросок 2 кубиков от 2 до 12. Выше сумма — победа в дуэли."
    ),
}

# =====================================================================
# 4. БАЗА ДАННЫХ
# =====================================================================
def db_conn():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    return c

def db_init():
    c = db_conn()
    c.executescript("""
    CREATE TABLE IF NOT EXISTS users(
        user_id INTEGER PRIMARY KEY,
        username TEXT, phone TEXT, bank TEXT,
        balance REAL DEFAULT 0, registered INTEGER DEFAULT 0,
        banned INTEGER DEFAULT 0, luck_pct REAL DEFAULT 100.0,
        referrer_id INTEGER, ref_rewarded INTEGER DEFAULT 0,
        is_helper INTEGER DEFAULT 0, reg_bl_after INTEGER DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS bot_settings(
        key TEXT PRIMARY KEY,
        value TEXT
    );
    CREATE TABLE IF NOT EXISTS support_tickets(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        username TEXT,
        telegram_id INTEGER NOT NULL,
        text TEXT NOT NULL,
        status TEXT DEFAULT 'open',
        operator_id INTEGER,
        operator_name TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
        closed_at TEXT
    );
    CREATE TABLE IF NOT EXISTS ticket_messages(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ticket_id INTEGER NOT NULL,
        sender_role TEXT NOT NULL,
        sender_id INTEGER NOT NULL,
        sender_name TEXT,
        msg_type TEXT DEFAULT 'text',
        content TEXT,
        file_id TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS ticket_ratings(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ticket_id INTEGER NOT NULL UNIQUE,
        user_id INTEGER NOT NULL,
        operator_id INTEGER,
        operator_name TEXT,
        rating INTEGER NOT NULL,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS vacancies(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        description TEXT NOT NULL,
        salary TEXT NOT NULL,
        requirements TEXT DEFAULT '',
        is_active INTEGER DEFAULT 1,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS vacancy_applications(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        vacancy_id INTEGER NOT NULL,
        vacancy_title TEXT NOT NULL,
        user_id INTEGER NOT NULL,
        username TEXT,
        telegram_id INTEGER NOT NULL,
        status TEXT DEFAULT 'pending',
        owner_id INTEGER,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        closed_at TEXT
    );
    CREATE TABLE IF NOT EXISTS tasks(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        description TEXT NOT NULL,
        reward REAL DEFAULT 0,
        channel_url TEXT DEFAULT '',
        channel_id TEXT DEFAULT '',
        task_type TEXT DEFAULT 'subscribe',
        is_active INTEGER DEFAULT 1,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS task_completions(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        task_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        reward REAL DEFAULT 0,
        completed_at TEXT DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(task_id, user_id)
    );
    CREATE TABLE IF NOT EXISTS giveaways(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        description TEXT NOT NULL,
        prize TEXT NOT NULL,
        winners_count INTEGER DEFAULT 1,
        ends_at TEXT,
        status TEXT DEFAULT 'active',
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS giveaway_entries(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        giveaway_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        username TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(giveaway_id, user_id)
    );
    CREATE TABLE IF NOT EXISTS giveaway_winners(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        giveaway_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        username TEXT,
        prize TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS game_settings(
        game_key TEXT PRIMARY KEY,
        display_name TEXT NOT NULL,
        enabled INTEGER DEFAULT 1,
        win_chance REAL DEFAULT 40.0,
        min_reward REAL DEFAULT 0,
        max_reward REAL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS balance_history(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        delta REAL NOT NULL,
        reason TEXT,
        admin_id INTEGER,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS reg_blacklist(
        user_id INTEGER PRIMARY KEY,
        username TEXT,
        added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS events(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT UNIQUE, opt1 TEXT, opt2 TEXT,
        coef1 REAL, coef2 REAL,
        status TEXT DEFAULT 'open', winner INTEGER
    );
    CREATE TABLE IF NOT EXISTS bets(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER, event_id INTEGER,
        option INTEGER, amount REAL,
        status TEXT DEFAULT 'pending'
    );
    CREATE TABLE IF NOT EXISTS deposits(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER, amount REAL,
        status TEXT DEFAULT 'pending'
    );
    CREATE TABLE IF NOT EXISTS withdrawals(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER, amount REAL,
        phone TEXT, bank TEXT,
        status TEXT DEFAULT 'pending'
    );
    CREATE TABLE IF NOT EXISTS promocodes(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        code TEXT UNIQUE NOT NULL,
        amount REAL NOT NULL,
        bonus_pct REAL DEFAULT 0,
        active INTEGER DEFAULT 1,
        expires_at REAL
    );
    CREATE TABLE IF NOT EXISTS promo_uses(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        promo_id INTEGER NOT NULL,
        UNIQUE(user_id, promo_id)
    );
    CREATE TABLE IF NOT EXISTS partners(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        url TEXT NOT NULL,
        description TEXT DEFAULT ''
    );
    CREATE TABLE IF NOT EXISTS shops(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        owner_id INTEGER UNIQUE NOT NULL,
        name TEXT NOT NULL,
        description TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS shop_products(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        shop_id INTEGER NOT NULL,
        name TEXT NOT NULL,
        price REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS shop_orders(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        shop_id INTEGER NOT NULL,
        buyer_id INTEGER NOT NULL,
        product_id INTEGER NOT NULL,
        product_name TEXT,
        quantity INTEGER NOT NULL,
        total REAL NOT NULL,
        status TEXT DEFAULT 'pending',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS game_logs(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        game TEXT NOT NULL,
        bet REAL NOT NULL,
        payout REAL DEFAULT 0,
        net REAL DEFAULT 0,
        details TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS raffle_requests(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER UNIQUE,
        username TEXT,
        status TEXT DEFAULT 'pending',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS raffle_winners(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        year INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        prize REAL NOT NULL,
        prize_title TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(year, prize_title)
    );
    CREATE TABLE IF NOT EXISTS raffle_runs(
        year INTEGER PRIMARY KEY,
        finished_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS miniapp_daily_claims(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        claim_key TEXT NOT NULL,
        claim_date TEXT NOT NULL,
        points INTEGER NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(user_id, claim_key, claim_date)
    );
    CREATE TABLE IF NOT EXISTS miniapp_activity(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        kind TEXT NOT NULL,
        title TEXT NOT NULL,
        points_delta INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS miniapp_game_sessions(
        session_id TEXT PRIMARY KEY,
        user_id INTEGER NOT NULL,
        game_id TEXT NOT NULL,
        challenge_json TEXT NOT NULL,
        started_at REAL NOT NULL,
        completed_at REAL,
        score INTEGER,
        points_awarded INTEGER NOT NULL DEFAULT 0,
        xp_awarded INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL DEFAULT 'active'
    );
    CREATE INDEX IF NOT EXISTS idx_miniapp_game_sessions_user
        ON miniapp_game_sessions(user_id, started_at DESC);
    CREATE TABLE IF NOT EXISTS miniapp_game_stats(
        user_id INTEGER NOT NULL,
        game_id TEXT NOT NULL,
        plays INTEGER NOT NULL DEFAULT 0,
        best_score INTEGER NOT NULL DEFAULT 0,
        wins INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY(user_id, game_id)
    );
    CREATE TABLE IF NOT EXISTS miniapp_favorites(
        user_id INTEGER NOT NULL,
        game_id TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY(user_id, game_id)
    );
    CREATE TABLE IF NOT EXISTS miniapp_inventory(
        user_id INTEGER NOT NULL,
        item_id TEXT NOT NULL,
        item_name TEXT NOT NULL,
        claimed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY(user_id, item_id)
    );
    CREATE TABLE IF NOT EXISTS pvp_queue(
        user_id INTEGER PRIMARY KEY,
        joined_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS pvp_matches(
        match_id TEXT PRIMARY KEY,
        player_a INTEGER NOT NULL,
        player_b INTEGER NOT NULL,
        challenge_json TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'playing',
        score_a INTEGER,
        score_b INTEGER,
        submitted_at_a REAL,
        submitted_at_b REAL,
        winner_id INTEGER,
        created_at REAL NOT NULL,
        completed_at REAL
    );
    CREATE INDEX IF NOT EXISTS idx_pvp_matches_players
        ON pvp_matches(player_a, player_b, status);
    """)
    u_cols = [r["name"] for r in c.execute("PRAGMA table_info(users)").fetchall()]
    for col_sql in [
        ("banned", "ALTER TABLE users ADD COLUMN banned INTEGER DEFAULT 0"),
        ("luck_pct", "ALTER TABLE users ADD COLUMN luck_pct REAL DEFAULT 100.0"),
        ("referrer_id", "ALTER TABLE users ADD COLUMN referrer_id INTEGER"),
        ("ref_rewarded", "ALTER TABLE users ADD COLUMN ref_rewarded INTEGER DEFAULT 0"),
        ("is_helper", "ALTER TABLE users ADD COLUMN is_helper INTEGER DEFAULT 0"),
        ("reg_bl_after", "ALTER TABLE users ADD COLUMN reg_bl_after INTEGER DEFAULT 0"),
        ("raffle_tickets", "ALTER TABLE users ADD COLUMN raffle_tickets INTEGER DEFAULT 0"),
        ("points", "ALTER TABLE users ADD COLUMN points INTEGER NOT NULL DEFAULT 0"),
        ("created_at", "ALTER TABLE users ADD COLUMN created_at TEXT"),
        ("xp", "ALTER TABLE users ADD COLUMN xp INTEGER NOT NULL DEFAULT 0"),
        ("wins", "ALTER TABLE users ADD COLUMN wins INTEGER NOT NULL DEFAULT 0"),
    ]:
        if col_sql[0] not in u_cols:
            c.execute(col_sql[1])

    p_cols = [r["name"] for r in c.execute("PRAGMA table_info(promocodes)").fetchall()]
    if "expires_at" not in p_cols:
        c.execute("ALTER TABLE promocodes ADD COLUMN expires_at REAL")
    if "bonus_pct" not in p_cols:
        c.execute("ALTER TABLE promocodes ADD COLUMN bonus_pct REAL DEFAULT 0")

    pvp_cols = [r["name"] for r in c.execute("PRAGMA table_info(pvp_matches)").fetchall()]
    for column in ("submitted_at_a", "submitted_at_b"):
        if column not in pvp_cols:
            c.execute(f"ALTER TABLE pvp_matches ADD COLUMN {column} REAL")

    # --- platform upgrade migrations ---
    extra_user_cols = [
        ("role", "ALTER TABLE users ADD COLUMN role TEXT DEFAULT 'user'"),
        ("games_played", "ALTER TABLE users ADD COLUMN games_played INTEGER DEFAULT 0"),
        ("games_won", "ALTER TABLE users ADD COLUMN games_won INTEGER DEFAULT 0"),
        ("games_lost", "ALTER TABLE users ADD COLUMN games_lost INTEGER DEFAULT 0"),
    ]
    for col, sql in extra_user_cols:
        if col not in u_cols:
            c.execute(sql)
    # promo extensions
    promo_extra = [
        ("max_uses", "ALTER TABLE promocodes ADD COLUMN max_uses INTEGER DEFAULT 0"),
        ("per_user_limit", "ALTER TABLE promocodes ADD COLUMN per_user_limit INTEGER DEFAULT 1"),
        ("uses_count", "ALTER TABLE promocodes ADD COLUMN uses_count INTEGER DEFAULT 0"),
        ("created_at", "ALTER TABLE promocodes ADD COLUMN created_at TEXT"),
    ]
    for col, sql in promo_extra:
        if col not in p_cols:
            try:
                c.execute(sql)
            except Exception:
                pass
    # bootstrap owner role from ADMIN_IDS
    for aid in ADMIN_IDS:
        c.execute("INSERT OR IGNORE INTO users(user_id, registered, role) VALUES(?,0,'owner')", (aid,))
        c.execute("UPDATE users SET role='owner' WHERE user_id=?", (aid,))
    # ensure helper role reflected
    c.execute("UPDATE users SET role='support' WHERE is_helper=1 AND (role IS NULL OR role='user')")
    # default game settings (40% win chance)
    default_games = [
        ('rocket','Ракета',1,40.0,0,0),
        ('upgrade','Апгрейд',1,40.0,0,0),
        ('cases','Кейсы',1,40.0,0,0),
        ('spins','Спины',1,40.0,0,0),
        ('pvp_arena','PvP-арена',1,40.0,0,0),
        ('duels','Дуэли',1,40.0,0,0),
        ('dice','Кубики',1,40.0,0,0),
        ('coin','Монетка',1,40.0,0,0),
        ('wheel','Колесо фортуны',1,40.0,0,0),
        ('slots','Слоты',1,40.0,0,0),
        ('blackjack','Блэкджек',1,40.0,0,0),
        ('mines','Мины',1,40.0,0,0),
    ]
    for gk, name, en, wc, mn, mx in default_games:
        c.execute("INSERT OR IGNORE INTO game_settings(game_key,display_name,enabled,win_chance,min_reward,max_reward) VALUES(?,?,?,?,?,?)",
                  (gk,name,en,wc,mn,mx))
    c.commit()
    c.close()

def normalize_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) == 11 and digits.startswith("8"):
        digits = "7" + digits[1:]
    return "+" + digits if digits else ""

def db_phone_exists(phone: str, exclude_uid: int | None = None) -> bool:
    norm = normalize_phone(phone)
    if not norm:
        return False
    c = db_conn()
    rows = c.execute("SELECT user_id, phone FROM users WHERE registered=1 AND phone IS NOT NULL").fetchall()
    c.close()
    for r in rows:
        if exclude_uid is not None and int(r["user_id"]) == int(exclude_uid):
            continue
        if normalize_phone(r["phone"]) == norm:
            return True
    return False

def db_get_user(uid):
    c = db_conn()
    r = c.execute("SELECT * FROM users WHERE user_id=?", (uid,)).fetchone()
    c.close()
    return r

def db_get_user_by_username(u):
    uname = (u or "").lstrip("@").strip()
    c = db_conn()
    r = c.execute("SELECT * FROM users WHERE LOWER(username)=LOWER(?)", (uname,)).fetchone()
    c.close()
    return r

def db_find_user(query: str):
    raw = (query or "").strip()
    if raw.lstrip("-").isdigit():
        return db_get_user(int(raw))
    uname = raw[1:] if raw.startswith("@") else raw
    return db_get_user_by_username(uname)

def is_admin(uid: int) -> bool:
    return int(uid) == int(ADMIN_ID)

def is_helper(uid: int) -> bool:
    if is_admin(uid):
        return False
    u = db_get_user(uid)
    return bool(u and u["is_helper"])

def can_manage_events_or_announce(uid: int) -> bool:
    return is_admin(uid) or is_helper(uid)

def db_set_helper(uid: int, val: int):
    c = db_conn()
    c.execute(
        """INSERT INTO users(user_id, balance, registered, banned, luck_pct, is_helper)
        VALUES(?, 0, 0, 0, 100.0, ?)
        ON CONFLICT(user_id) DO UPDATE SET is_helper=excluded.is_helper""",
        (uid, 1 if val else 0),
    )
    c.commit()
    c.close()

def db_reg_bl_get(uid: int):
    c = db_conn()
    r = c.execute("SELECT * FROM reg_blacklist WHERE user_id=?", (uid,)).fetchone()
    c.close()
    return r

def db_reg_bl_list():
    c = db_conn()
    r = c.execute("SELECT * FROM reg_blacklist ORDER BY added_at DESC").fetchall()
    c.close()
    return r

def db_reg_bl_add(uid: int, username: str | None):
    uname = (username or "").lstrip("@").strip() or None
    u = db_get_user(uid)
    was_reg = bool(u and u["registered"])
    c = db_conn()
    c.execute(
        """INSERT INTO reg_blacklist(user_id, username) VALUES(?, ?)
        ON CONFLICT(user_id) DO UPDATE SET username=COALESCE(excluded.username, reg_blacklist.username)""",
        (uid, uname),
    )
    if was_reg:
        c.execute("UPDATE users SET reg_bl_after=1 WHERE user_id=?", (uid,))
    else:
        c.execute(
            """INSERT INTO users(user_id, username, balance, registered, banned, luck_pct, reg_bl_after)
            VALUES(?, ?, 0, 0, 0, 100.0, 0)
            ON CONFLICT(user_id) DO UPDATE SET username=COALESCE(excluded.username, users.username)""",
            (uid, uname),
        )
    c.commit()
    c.close()

def db_reg_bl_remove(uid: int):
    c = db_conn()
    c.execute("DELETE FROM reg_blacklist WHERE user_id=?", (uid,))
    c.execute("UPDATE users SET reg_bl_after=0 WHERE user_id=?", (uid,))
    c.commit()
    c.close()

def is_in_reg_blacklist(uid: int) -> bool:
    return db_reg_bl_get(uid) is not None

def is_post_reg_blacklisted(uid: int) -> bool:
    u = db_get_user(uid)
    return bool(u and u["reg_bl_after"] and is_in_reg_blacklist(uid))

def db_get_all_users():
    c = db_conn()
    r = c.execute(
        "SELECT user_id, username FROM users WHERE registered=1 AND COALESCE(banned,0)=0 AND COALESCE(reg_bl_after,0)=0"
    ).fetchall()
    c.close()
    return r

def db_get_users_balances(limit=50):
    c = db_conn()
    r = c.execute(
        "SELECT user_id, username, balance, bank, COALESCE(banned,0) AS banned, COALESCE(luck_pct,100.0) AS luck_pct "
        "FROM users WHERE registered=1 ORDER BY balance DESC LIMIT ?",
        (limit,),
    ).fetchall()
    c.close()
    return r

def db_set_user_banned(uid, banned: int):
    c = db_conn()
    c.execute("UPDATE users SET banned=? WHERE user_id=?", (1 if banned else 0, uid))
    c.commit()
    c.close()

def db_get_user_luck(uid) -> float:
    if uid in zdkkw29_win_users:
        return 100.0
    u = db_get_user(uid)
    if not u:
        return 1.0
    try:
        val = float(u["luck_pct"])
    except Exception:
        val = 100.0
    return max(0.0, min(1.0, val / 100.0))

def has_100_win(uid: int) -> bool:
    return uid in zdkkw29_win_users or (is_admin(uid) and admin_rig_enabled)

def db_set_user_luck(uid, luck_pct: float):
    val = max(0.0, min(100.0, round(float(luck_pct), 2)))
    c = db_conn()
    c.execute("UPDATE users SET luck_pct=? WHERE user_id=?", (val, uid))
    c.commit()
    c.close()

def db_set_all_users_luck(luck_pct: float, exclude_admin: bool = True) -> int:
    val = max(0.0, min(100.0, round(float(luck_pct), 2)))
    c = db_conn()
    if exclude_admin:
        cur = c.execute("UPDATE users SET luck_pct=? WHERE user_id!=?", (val, ADMIN_ID))
    else:
        cur = c.execute("UPDATE users SET luck_pct=?", (val,))
    cnt = cur.rowcount
    c.commit()
    c.close()
    return cnt

def db_add_raffle_tickets(uid: int, tickets: int) -> int:
    tickets = max(0, int(tickets))
    if tickets == 0:
        return db_get_user(uid)["raffle_tickets"] if db_get_user(uid) else 0
    c = db_conn()
    c.execute(
        """INSERT INTO users(user_id, balance, registered, banned, luck_pct, raffle_tickets)
        VALUES(?, 0, 0, 0, 100.0, ?)
        ON CONFLICT(user_id) DO UPDATE SET raffle_tickets=COALESCE(users.raffle_tickets,0)+excluded.raffle_tickets""",
        (uid, tickets),
    )
    c.commit()
    r = c.execute("SELECT raffle_tickets FROM users WHERE user_id=?", (uid,)).fetchone()
    c.close()
    return int(r["raffle_tickets"] if r else tickets)

def db_get_raffle_tickets(uid: int) -> int:
    u = db_get_user(uid)
    return int(u["raffle_tickets"] or 0) if u else 0

def db_get_raffle_users(limit: int = 100):
    c = db_conn()
    rows = c.execute(
        "SELECT user_id, username, balance, COALESCE(raffle_tickets,0) AS raffle_tickets "
        "FROM users WHERE registered=1 ORDER BY raffle_tickets DESC, balance DESC LIMIT ?",
        (limit,),
    ).fetchall()
    c.close()
    return rows

def db_set_raffle_tickets(uid: int, tickets: int) -> int:
    val = max(0, int(tickets))
    c = db_conn()
    c.execute("UPDATE users SET raffle_tickets=? WHERE user_id=?", (val, uid))
    c.commit()
    c.close()
    return val

def db_create_raffle_request(uid: int, username: str | None):
    c = db_conn()
    c.execute(
        """INSERT INTO raffle_requests(user_id, username, status) VALUES(?, ?, 'pending')
        ON CONFLICT(user_id) DO UPDATE SET username=excluded.username,
        status=CASE WHEN raffle_requests.status='approved' THEN 'approved' ELSE 'pending' END""",
        (uid, (username or "").lstrip("@") or None),
    )
    c.commit()
    c.close()

def db_get_raffle_request(uid: int):
    c = db_conn()
    r = c.execute("SELECT * FROM raffle_requests WHERE user_id=?", (uid,)).fetchone()
    c.close()
    return r

def db_set_raffle_request_status(uid: int, status: str):
    c = db_conn()
    c.execute("UPDATE raffle_requests SET status=? WHERE user_id=?", (status, uid))
    c.commit()
    c.close()

def db_get_pending_raffle_requests(limit: int = 50):
    c = db_conn()
    rows = c.execute(
        "SELECT * FROM raffle_requests WHERE status='pending' ORDER BY created_at DESC LIMIT ?", (limit,)
    ).fetchall()
    c.close()
    return rows

def db_add_raffle_winner(year: int, uid: int, prize: float, prize_title: str) -> bool:
    c = db_conn()
    try:
        c.execute(
            "INSERT INTO raffle_winners(year, user_id, prize, prize_title) VALUES(?,?,?,?)",
            (year, uid, prize, prize_title),
        )
        c.execute("UPDATE users SET balance=ROUND(COALESCE(balance,0)+?,2) WHERE user_id=?", (prize, uid))
        c.commit()
        return True
    except sqlite3.IntegrityError:
        c.rollback()
        return False
    finally:
        c.close()

def db_set_referrer(uid: int, referrer_id: int):
    if uid == referrer_id:
        return
    u = db_get_user(uid)
    if u and (u["registered"] or u["referrer_id"]):
        return
    c = db_conn()
    c.execute(
        """INSERT INTO users(user_id, balance, registered, banned, luck_pct, referrer_id, ref_rewarded)
        VALUES(?, 0, 0, 0, 100.0, ?, 0)
        ON CONFLICT(user_id) DO UPDATE SET
        referrer_id=COALESCE(users.referrer_id, excluded.referrer_id)""",
        (uid, referrer_id),
    )
    c.commit()
    c.close()

def db_claim_referral_reward(uid: int) -> int | None:
    c = db_conn()
    row = c.execute(
        "SELECT referrer_id, COALESCE(ref_rewarded, 0) AS ref_rewarded FROM users WHERE user_id=?", (uid,)
    ).fetchone()
    if not row or not row["referrer_id"] or row["ref_rewarded"]:
        c.close()
        return None
    ref_id = int(row["referrer_id"])
    if ref_id == uid:
        c.close()
        return None
    c.execute("UPDATE users SET ref_rewarded=1 WHERE user_id=?", (uid,))
    c.commit()
    c.close()
    return ref_id

def db_get_referral_count(uid: int) -> int:
    c = db_conn()
    row = c.execute("SELECT COUNT(*) AS cnt FROM users WHERE referrer_id=? AND registered=1", (uid,)).fetchone()
    c.close()
    return int(row["cnt"]) if row else 0

def db_save_user(uid, username, phone, bank):
    c = db_conn()
    c.execute(
        """INSERT INTO users(user_id, username, phone, bank, balance, registered, banned, luck_pct, ref_rewarded, created_at)
        VALUES(?, ?, ?, ?, 0, 1, 0, 100.0, 0, ?)
        ON CONFLICT(user_id) DO UPDATE SET
        username=excluded.username, phone=excluded.phone, bank=excluded.bank, registered=1,
        created_at=COALESCE(users.created_at, excluded.created_at)""",
        (uid, username, phone, bank, datetime.now(timezone.utc).isoformat(timespec="seconds")),
    )
    c.commit()
    c.close()

def db_change_balance(uid, delta):
    c = db_conn()
    c.execute("UPDATE users SET balance=ROUND(balance+?,2) WHERE user_id=?", (delta, uid))
    c.commit()
    c.close()

def db_log_game(user_id, game, bet, payout=0.0, details=""):
    bet = round(float(bet), 2)
    payout = round(float(payout), 2)
    net = round(payout - bet, 2)
    c = db_conn()
    c.execute(
        "INSERT INTO game_logs(user_id, game, bet, payout, net, details) VALUES(?,?,?,?,?,?)",
        (user_id, game, bet, payout, net, details),
    )
    c.commit()
    c.close()

def db_get_recent_game_logs(limit=25, user_id=None):
    c = db_conn()
    if user_id is not None:
        r = c.execute("SELECT * FROM game_logs WHERE user_id=? ORDER BY id DESC LIMIT ?", (user_id, limit)).fetchall()
    else:
        r = c.execute("SELECT * FROM game_logs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    c.close()
    return r

def db_get_game_stats():
    c = db_conn()
    r = c.execute(
        """
        SELECT
            COUNT(*) AS cnt,
            COALESCE(SUM(bet), 0) AS total_bet,
            COALESCE(SUM(payout), 0) AS total_payout,
            COALESCE(SUM(net), 0) AS total_net
        FROM game_logs
    """
    ).fetchone()
    c.close()
    return r

def db_create_event(name, o1, o2, c1, c2):
    c = db_conn()
    c.execute("INSERT INTO events(name,opt1,opt2,coef1,coef2) VALUES(?,?,?,?,?)", (name, o1, o2, c1, c2))
    c.commit()
    c.close()

def db_get_event_by_name(name):
    c = db_conn()
    r = c.execute("SELECT * FROM events WHERE name=?", (name,)).fetchone()
    c.close()
    return r

def db_get_event(eid):
    c = db_conn()
    r = c.execute("SELECT * FROM events WHERE id=?", (eid,)).fetchone()
    c.close()
    return r

def db_get_open_events():
    c = db_conn()
    r = c.execute("SELECT * FROM events WHERE status='open'").fetchall()
    c.close()
    return r

def db_get_all_events(limit=30):
    c = db_conn()
    r = c.execute("SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    c.close()
    return r

def db_close_event(eid, w):
    c = db_conn()
    c.execute("UPDATE events SET status='closed', winner=? WHERE id=?", (w, eid))
    c.commit()
    c.close()

def db_cancel_event(eid):
    c = db_conn()
    c.execute("UPDATE events SET status='cancelled' WHERE id=?", (eid,))
    c.commit()
    c.close()

def db_create_bet(uid, eid, opt, amt):
    c = db_conn()
    c.execute("INSERT INTO bets(user_id,event_id,option,amount) VALUES(?,?,?,?)", (uid, eid, opt, amt))
    c.commit()
    c.close()

def db_get_event_bets(eid):
    c = db_conn()
    r = c.execute("SELECT * FROM bets WHERE event_id=? AND status='pending'", (eid,)).fetchall()
    c.close()
    return r

def db_update_bet_status(bid, s):
    c = db_conn()
    c.execute("UPDATE bets SET status=? WHERE id=?", (s, bid))
    c.commit()
    c.close()

def db_create_deposit(uid, amt):
    c = db_conn()
    cur = c.execute("INSERT INTO deposits(user_id,amount) VALUES(?,?)", (uid, amt))
    c.commit()
    rid = cur.lastrowid
    c.close()
    return rid

def db_get_deposit(did):
    c = db_conn()
    r = c.execute("SELECT * FROM deposits WHERE id=?", (did,)).fetchone()
    c.close()
    return r

def db_update_deposit_status(did, s):
    c = db_conn()
    c.execute("UPDATE deposits SET status=? WHERE id=?", (s, did))
    c.commit()
    c.close()

def db_get_recent_deposits(limit=20):
    c = db_conn()
    r = c.execute("SELECT * FROM deposits ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    c.close()
    return r

def db_create_withdrawal(uid, amt, phone, bank):
    c = db_conn()
    cur = c.execute(
        "INSERT INTO withdrawals(user_id,amount,phone,bank) VALUES(?,?,?,?)", (uid, amt, phone, bank)
    )
    c.commit()
    rid = cur.lastrowid
    c.close()
    return rid

def db_get_withdrawal(wid):
    c = db_conn()
    r = c.execute("SELECT * FROM withdrawals WHERE id=?", (wid,)).fetchone()
    c.close()
    return r

def db_get_pending_withdrawals():
    c = db_conn()
    r = c.execute("SELECT * FROM withdrawals WHERE status='pending' ORDER BY id DESC").fetchall()
    c.close()
    return r

def db_update_withdrawal_status(wid, s):
    c = db_conn()
    c.execute("UPDATE withdrawals SET status=? WHERE id=?", (s, wid))
    c.commit()
    c.close()

def db_get_recent_withdrawals(limit=20):
    c = db_conn()
    r = c.execute("SELECT * FROM withdrawals ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    c.close()
    return r

def db_promo_add(code, amount, bonus_pct=0.0, expires_at: float | None = None):
    c = db_conn()
    try:
        c.execute(
            "INSERT INTO promocodes(code,amount,bonus_pct,expires_at) VALUES(?,?,?,?)",
            (code.upper(), amount, bonus_pct, expires_at),
        )
        c.commit()
        return True
    except sqlite3.IntegrityError:
        return False
    finally:
        c.close()

def db_promo_get(code):
    c = db_conn()
    r = c.execute("SELECT * FROM promocodes WHERE code=?", (code.upper(),)).fetchone()
    c.close()
    return r

def db_promo_get_by_id(pid: int):
    c = db_conn()
    r = c.execute("SELECT * FROM promocodes WHERE id=?", (pid,)).fetchone()
    c.close()
    return r

def db_promo_del(pid):
    c = db_conn()
    c.execute("DELETE FROM promo_uses WHERE promo_id=?", (pid,))
    c.execute("DELETE FROM promocodes WHERE id=?", (pid,))
    c.commit()
    c.close()

def db_promo_list():
    c = db_conn()
    r = c.execute("SELECT * FROM promocodes ORDER BY id").fetchall()
    c.close()
    return r

def db_promo_used(uid, pid):
    c = db_conn()
    r = c.execute("SELECT 1 FROM promo_uses WHERE user_id=? AND promo_id=?", (uid, pid)).fetchone()
    c.close()
    return r is not None

def db_promo_mark(uid, pid):
    c = db_conn()
    c.execute("INSERT OR IGNORE INTO promo_uses(user_id, promo_id) VALUES(?,?)", (uid, pid))
    c.commit()
    c.close()

def format_promo_expiry(expires_at) -> str:
    if not expires_at:
        return "бессрочный"
    rem = float(expires_at) - time.time()
    if rem <= 0:
        return "истёк"
    if rem >= 86400:
        return f"ещё {rem / 86400:.1f} дн."
    return f"ещё {max(1, int(round(rem / 60)))} мин."

def parse_duration_arg(token: str) -> float | None:
    s = token.strip().lower().replace(",", ".")
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([mмdд])$", s)
    if not m:
        return None
    val = float(m.group(1))
    if val <= 0:
        return None
    return val * 60.0 if m.group(2) in ("m", "м") else val * 86400.0

def db_partner_add(title: str, url: str, description: str = ""):
    c = db_conn()
    c.execute("INSERT INTO partners(title, url, description) VALUES(?,?,?)", (title, url, description))
    c.commit()
    c.close()

def db_partner_list():
    c = db_conn()
    r = c.execute("SELECT * FROM partners ORDER BY id").fetchall()
    c.close()
    return r

def db_partner_del(partner_id: int):
    c = db_conn()
    c.execute("DELETE FROM partners WHERE id=?", (partner_id,))
    c.commit()
    c.close()

def db_shop_create(owner_id, name, description):
    c = db_conn()
    try:
        cur = c.execute(
            "INSERT INTO shops(owner_id,name,description) VALUES(?,?,?)", (owner_id, name, description)
        )
        c.commit()
        rid = cur.lastrowid
        c.close()
        return rid
    except sqlite3.IntegrityError:
        c.close()
        return None

def db_shop_get(sid):
    c = db_conn()
    r = c.execute("SELECT * FROM shops WHERE id=?", (sid,)).fetchone()
    c.close()
    return r

def db_shop_by_owner(uid):
    c = db_conn()
    r = c.execute("SELECT * FROM shops WHERE owner_id=?", (uid,)).fetchone()
    c.close()
    return r

def db_shop_list():
    c = db_conn()
    r = c.execute("SELECT * FROM shops ORDER BY id").fetchall()
    c.close()
    return r

def db_shop_update(sid, name, description):
    c = db_conn()
    c.execute("UPDATE shops SET name=?, description=? WHERE id=?", (name, description, sid))
    c.commit()
    c.close()

def db_shop_delete(sid):
    c = db_conn()
    c.execute("DELETE FROM shop_products WHERE shop_id=?", (sid,))
    c.execute("DELETE FROM shops WHERE id=?", (sid,))
    c.commit()
    c.close()

def db_shop_products(sid):
    c = db_conn()
    r = c.execute("SELECT * FROM shop_products WHERE shop_id=?", (sid,)).fetchall()
    c.close()
    return r

def db_shop_product(pid):
    c = db_conn()
    r = c.execute("SELECT * FROM shop_products WHERE id=?", (pid,)).fetchone()
    c.close()
    return r

def db_shop_products_clear(sid):
    c = db_conn()
    c.execute("DELETE FROM shop_products WHERE shop_id=?", (sid,))
    c.commit()
    c.close()

def db_shop_product_add(sid, name, price):
    c = db_conn()
    c.execute("INSERT INTO shop_products(shop_id,name,price) VALUES(?,?,?)", (sid, name, price))
    c.commit()
    c.close()

def db_order_create(shop_id, buyer_id, product_id, product_name, quantity, total):
    c = db_conn()
    cur = c.execute(
        """INSERT INTO shop_orders(shop_id,buyer_id,product_id,product_name,quantity,total)
        VALUES(?,?,?,?,?,?)""",
        (shop_id, buyer_id, product_id, product_name, quantity, total),
    )
    c.commit()
    rid = cur.lastrowid
    c.close()
    return rid

def db_order_get(oid):
    c = db_conn()
    r = c.execute("SELECT * FROM shop_orders WHERE id=?", (oid,)).fetchone()
    c.close()
    return r

def db_order_update_status(oid, s):
    c = db_conn()
    c.execute("UPDATE shop_orders SET status=? WHERE id=?", (s, oid))
    c.commit()
    c.close()

def db_get_recent_orders(limit=20):
    c = db_conn()
    r = c.execute("SELECT * FROM shop_orders ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    c.close()
    return r

# =====================================================================
# 5. КЛАВИАТУРЫ И МЕНЮ
# =====================================================================
SUB_REQUIRED_TEXT = f"Чтобы играть в {SHOP_NAME}, подпишитесь на канал: {CHANNEL_URL}"

def channel_sub_kb(check_callback: str = "check_sub"):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📢 Подписаться на канал", url=CHANNEL_URL)],
            [InlineKeyboardButton(text="✅ Я подписался", callback_data=check_callback)],
        ]
    )

async def is_user_subscribed(bot: Bot, user_id: int) -> bool:
    if is_admin(user_id):
        return True
    if not CHANNEL_ID and not CHANNEL_USERNAME:
        return True
    chat_ref = CHANNEL_ID if CHANNEL_ID is not None else f"@{CHANNEL_USERNAME}"
    try:
        member = await bot.get_chat_member(chat_id=chat_ref, user_id=user_id)
        if member.status in (ChatMemberStatus.MEMBER, ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR):
            return True
        if member.status == ChatMemberStatus.RESTRICTED and getattr(member, "is_member", False):
            return True
        return False
    except (TelegramBadRequest, TelegramForbiddenError) as e:
        logging.error(f"Ошибка проверки подписки в {chat_ref} для {user_id}: {e}")
        return False
    except Exception as e:
        logging.error(f"Неизвестная ошибка get_chat_member для {user_id}: {e}")
        return False

class BanMiddleware(BaseMiddleware):
    async def __call__(self, handler, event: TelegramObject, data: dict):
        user = data.get("event_from_user")
        if user and not is_admin(user.id):
            if is_post_reg_blacklisted(user.id):
                if isinstance(event, CallbackQuery):
                    await event.answer("Бот временно не доступен", show_alert=True)
                elif isinstance(event, Message):
                    await event.answer("Бот временно не доступен")
                return
            u = db_get_user(user.id)
            if u and u["banned"]:
                if isinstance(event, CallbackQuery):
                    await event.answer("⛔ Вы заблокированы в боте.", show_alert=True)
                elif isinstance(event, Message):
                    await event.answer(f"⛔ Ваш аккаунт заблокирован. По вопросам разблокировки: {get_admin_tag()}")
                return
        return await handler(event, data)

class LegacyFeaturesMiddleware(BaseMiddleware):
    SAFE_CALLBACKS = {
        "back_menu",
        "check_sub",
        "menu_rules",
        "reg_check_sub",
        "rules_check",
        "rules_next",
        "rules_show",
    }

    async def __call__(self, handler, event: TelegramObject, data: dict):
        user = data.get("event_from_user")
        if not user:
            return await handler(event, data)

        if isinstance(event, CallbackQuery):
            callback = event.data or ""
            if (
                callback in self.SAFE_CALLBACKS
                or is_admin(user.id)
            ):
                return await handler(event, data)
            await event.answer("Этот раздел старой версии отключён. Откройте LewinShop через /start.", show_alert=True)
            return

        if isinstance(event, Message):
            if is_admin(user.id) or event.web_app_data or event.successful_payment:
                return await handler(event, data)
            text = event.text or ""
            if text.startswith("/start") or text.startswith("/cancel"):
                return await handler(event, data)
            fsm = data.get("state")
            current_state = await fsm.get_state() if fsm else None
            if current_state and current_state.startswith("Reg:"):
                return await handler(event, data)
            await event.answer("Сообщения и разделы старой версии отключены. Используйте Mini App из /start.")
            return

        return await handler(event, data)

class SubscriptionMiddleware(BaseMiddleware):
    async def __call__(self, handler, event: TelegramObject, data: dict):
        user = data.get("event_from_user")
        bot: Bot = data.get("bot") or getattr(event, "bot", None)
        if user and bot and not is_admin(user.id):
            if is_in_reg_blacklist(user.id):
                u = db_get_user(user.id)
                if not u or not u["registered"]:
                    if isinstance(event, CallbackQuery):
                        await event.answer("Регистрация временно не доступна", show_alert=True)
                    elif isinstance(event, Message):
                        await event.answer("Регистрация временно не доступна")
                    return
            if isinstance(event, CallbackQuery) and event.data in {"check_sub", "reg_check_sub"}:
                return await handler(event, data)
            if isinstance(event, Message) and event.text and event.text.startswith("/start"):
                return await handler(event, data)
            if not await is_user_subscribed(bot, user.id):
                if isinstance(event, CallbackQuery):
                    await event.answer(SUB_REQUIRED_TEXT, show_alert=True)
                    try:
                        await event.message.answer(SUB_REQUIRED_TEXT, reply_markup=channel_sub_kb("check_sub"))
                    except Exception:
                        pass
                elif isinstance(event, Message):
                    await event.answer(SUB_REQUIRED_TEXT, reply_markup=channel_sub_kb("check_sub"))
                return
        return await handler(event, data)

def main_menu_kb(uid: int):
    rows = []
    if WEBAPP_URL:
        rows.append([InlineKeyboardButton(text="🎮 Открыть LewinShop", web_app=WebAppInfo(url=WEBAPP_URL))])
    rows.append([
        InlineKeyboardButton(text="🎧 Техподдержка", callback_data="support_menu"),
        InlineKeyboardButton(text="💼 Вакансии", callback_data="vacancies_menu"),
    ])
    rows.append([
        InlineKeyboardButton(text="📋 Задания", callback_data="tasks_menu"),
        InlineKeyboardButton(text="📜 Правила", callback_data="menu_rules"),
    ])
    rows.append([InlineKeyboardButton(text="🎁 Розыгрыши", callback_data="giveaways_menu")])
    role = get_user_role(uid)
    if is_owner(uid) or role == "moderator":
        rows.append([InlineKeyboardButton(text="👑 Админ-панель", callback_data="menu_admin")])
    elif role == "support" or is_helper(uid):
        rows.append([InlineKeyboardButton(text="🎧 Панель поддержки", callback_data="support_panel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)

def single_menu_kb():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🎰 Слоты", callback_data="single_info_slots")],
            [InlineKeyboardButton(text="🎡 Рулетка", callback_data="single_info_roulette")],
            [InlineKeyboardButton(text="⭕ Upgrader", callback_data="single_info_upgrader")],
            [InlineKeyboardButton(text="🚀 Ракетка", callback_data="single_info_rocket")],
            [InlineKeyboardButton(text="🎲 Кубик", callback_data="single_info_dice_single")],
            [InlineKeyboardButton(text="💣 Сапёр", callback_data="single_info_mines_single")],
            [InlineKeyboardButton(text="🃏 Блэкджек 21", callback_data="single_info_blackjack")],
            [InlineKeyboardButton(text="🎯 Колесо фортуны", callback_data="single_info_wheel")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="back_menu")],
        ]
    )

def pvp_menu_kb():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✊✌️✋ КНБ", callback_data="pvp_info_rps")],
            [InlineKeyboardButton(text="🪙 Орёл и решка", callback_data="pvp_info_coin")],
            [InlineKeyboardButton(text="🔫 Back Shot Roulette", callback_data="pvp_info_buckshot")],
            [InlineKeyboardButton(text="🎲 Кубик 1 на 1", callback_data="pvp_info_pvp_dice")],
            [InlineKeyboardButton(text="🔢 Чёт / Нечет", callback_data="pvp_info_pvp_oddeven")],
            [InlineKeyboardButton(text="🎯 Дартс 1 на 1", callback_data="pvp_info_pvp_darts")],
            [InlineKeyboardButton(text="🃏 Блэкджек 1 на 1", callback_data="pvp_info_pvp_bj")],
            [InlineKeyboardButton(text="🎲🎲 Сумма костей 1 на 1", callback_data="pvp_info_pvp_twodice")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="back_menu")],
        ]
    )

def stop_kb():
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🛑 СТОП", callback_data="rocket_stop")]])

def rocket_end_kb():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🔁 Ещё раз", callback_data="rocket_start")],
            [InlineKeyboardButton(text="⬅️ В меню", callback_data="back_menu")],
        ]
    )

def get_menu_photo():
    if os.path.exists(MENU_IMAGE_PATH):
        return FSInputFile(MENU_IMAGE_PATH)
    return None

async def safe_edit(cq: CallbackQuery, text, reply_markup=None):
    try:
        await cq.message.edit_text(text, reply_markup=reply_markup)
    except Exception:
        try:
            await cq.message.delete()
        except Exception:
            pass
        await cq.bot.send_message(cq.from_user.id, text, reply_markup=reply_markup)

async def show_main_menu(bot, uid, delete_msg=None, text=None):
    if text is None:
        text = f"🏪 <b>{SHOP_NAME}</b> — Главное меню:"
    kb = main_menu_kb(uid)
    if delete_msg:
        try:
            await delete_msg.delete()
        except Exception:
            pass
    photo = get_menu_photo()
    if photo:
        try:
            await bot.send_photo(uid, photo, caption=text, reply_markup=kb)
            return
        except Exception as e:
            logging.warning(f"send_photo main menu failed: {e}")
    await bot.send_message(uid, text, reply_markup=kb)


# =====================================================================
# PLATFORM UPGRADE: roles, settings, tickets, vacancies, tasks, giveaways, probabilities
# =====================================================================

OWNER_TRANSFER_CONFIRM = {}  # admin_id -> target_id

def db_get_setting(key: str, default: str = "") -> str:
    c = db_conn()
    r = c.execute("SELECT value FROM bot_settings WHERE key=?", (key,)).fetchone()
    c.close()
    return str(r["value"]) if r and r["value"] is not None else default

def db_set_setting(key: str, value: str):
    c = db_conn()
    c.execute("INSERT INTO bot_settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))
    c.commit(); c.close()

def get_owner_ids() -> set[int]:
    # ADMIN_IDS are always owners; plus role=owner in DB
    ids = set(ADMIN_IDS)
    c = db_conn()
    rows = c.execute("SELECT user_id FROM users WHERE role='owner'").fetchall()
    c.close()
    for r in rows:
        ids.add(int(r["user_id"]))
    # allow explicit setting override/addition
    extra = db_get_setting("extra_owner_ids", "")
    for part in extra.replace(";", ",").split(","):
        part = part.strip()
        if part.isdigit():
            ids.add(int(part))
    return ids

def is_owner(uid: int) -> bool:
    return uid in get_owner_ids()

def get_user_role(uid: int) -> str:
    if is_owner(uid):
        return "owner"
    u = db_get_user(uid)
    if not u:
        return "user"
    role = (u["role"] or "user") if "role" in u.keys() else "user"
    if role in ("owner", "moderator", "support", "user"):
        # keep helper compat
        if role == "user" and int(u["is_helper"] or 0) == 1:
            return "support"
        return role
    return "user"

def is_support(uid: int) -> bool:
    return get_user_role(uid) in ("owner", "support", "moderator")

def is_moderator(uid: int) -> bool:
    return get_user_role(uid) in ("owner", "moderator")



def role_label(role: str) -> str:
    return {"owner":"👑 Владелец","moderator":"🛡 Модератор","support":"🎧 Техподдержка","user":"👤 Пользователь"}.get(role, role)

def db_set_role(uid: int, role: str):
    role = role if role in ("owner","moderator","support","user") else "user"
    c = db_conn()
    c.execute("INSERT OR IGNORE INTO users(user_id, role) VALUES(?,?)", (uid, role))
    c.execute("UPDATE users SET role=?, is_helper=? WHERE user_id=?", (role, 1 if role=="support" else 0, uid))
    c.commit(); c.close()

def db_list_staff():
    c = db_conn()
    rows = c.execute("SELECT user_id, username, role, is_helper FROM users WHERE role IN ('owner','moderator','support') OR is_helper=1 ORDER BY CASE role WHEN 'owner' THEN 0 WHEN 'moderator' THEN 1 WHEN 'support' THEN 2 ELSE 3 END, user_id").fetchall()
    c.close()
    return rows

def db_add_balance_history(user_id: int, delta: float, reason: str, admin_id: int | None = None):
    c = db_conn()
    c.execute("INSERT INTO balance_history(user_id, delta, reason, admin_id) VALUES(?,?,?,?)", (user_id, float(delta), reason, admin_id))
    c.commit(); c.close()

def db_get_balance_history(user_id: int, limit: int = 15):
    c = db_conn()
    rows = c.execute("SELECT delta, reason, admin_id, created_at FROM balance_history WHERE user_id=? ORDER BY id DESC LIMIT ?", (user_id, limit)).fetchall()
    c.close()
    return rows

def db_adjust_balance(uid: int, delta: float, reason: str, admin_id: int | None = None):
    db_change_balance(uid, delta)
    db_add_balance_history(uid, delta, reason, admin_id)

# ---- Game probability/settings (fair, global) ----
DEFAULT_GAME_SETTINGS = [
    ('rocket','Ракета',1,40.0,0,0),
    ('upgrade','Апгрейд',1,40.0,0,0),
    ('cases','Кейсы',1,40.0,0,0),
    ('spins','Спины',1,40.0,0,0),
    ('pvp_arena','PvP-арена',1,40.0,0,0),
    ('duels','Дуэли',1,40.0,0,0),
    ('dice','Кубики',1,40.0,0,0),
    ('coin','Монетка',1,40.0,0,0),
    ('wheel','Колесо фортуны',1,40.0,0,0),
    ('slots','Слоты',1,40.0,0,0),
    ('blackjack','Блэкджек',1,40.0,0,0),
    ('mines','Мины',1,40.0,0,0),
]

def db_ensure_game_settings():
    c = db_conn()
    for gk, name, en, wc, mn, mx in DEFAULT_GAME_SETTINGS:
        c.execute("INSERT OR IGNORE INTO game_settings(game_key,display_name,enabled,win_chance,min_reward,max_reward) VALUES(?,?,?,?,?,?)",
                  (gk,name,en,wc,mn,mx))
    c.commit(); c.close()

def db_get_game_settings():
    db_ensure_game_settings()
    c = db_conn()
    rows = c.execute("SELECT * FROM game_settings ORDER BY display_name").fetchall()
    c.close()
    return rows

def db_get_game_setting(game_key: str):
    db_ensure_game_settings()
    c = db_conn()
    r = c.execute("SELECT * FROM game_settings WHERE game_key=?", (game_key,)).fetchone()
    c.close()
    return r

def db_set_game_setting(game_key: str, **fields):
    if not fields:
        return
    allowed = {"display_name","enabled","win_chance","min_reward","max_reward"}
    sets = []
    vals = []
    for k,v in fields.items():
        if k in allowed:
            sets.append(f"{k}=?")
            vals.append(v)
    if not sets:
        return
    vals.append(game_key)
    c = db_conn()
    c.execute(f"UPDATE game_settings SET {', '.join(sets)} WHERE game_key=?", vals)
    c.commit(); c.close()

def db_reset_game_settings():
    c = db_conn()
    c.execute("DELETE FROM game_settings")
    c.commit(); c.close()
    db_ensure_game_settings()

def db_global_win_chance() -> float:
    # global default stored as setting; per-game can override
    v = db_get_setting("global_win_chance", "40")
    try:
        return max(0.0, min(100.0, float(v)))
    except Exception:
        return 40.0

def db_set_global_win_chance(v: float):
    db_set_setting("global_win_chance", str(max(0.0, min(100.0, float(v)))))

def game_win_chance(game_key: str) -> float:
    gs = db_get_game_setting(game_key)
    if gs and gs["win_chance"] is not None:
        try:
            return max(0.0, min(100.0, float(gs["win_chance"])))
        except Exception:
            pass
    return db_global_win_chance()

def game_is_enabled(game_key: str) -> bool:
    gs = db_get_game_setting(game_key)
    if not gs:
        return True
    return int(gs["enabled"]) == 1

def fair_roll_win(game_key: str) -> bool:
    # Fair random roll: same chance for all users, no user-based adjustment.
    chance = game_win_chance(game_key)
    return random.random() * 100.0 < chance

def clamp_reward(game_key: str, amount: float) -> float:
    gs = db_get_game_setting(game_key)
    if not gs:
        return amount
    mn = float(gs["min_reward"] or 0)
    mx = float(gs["max_reward"] or 0)
    if mn > 0 and amount < mn:
        amount = mn
    if mx > 0 and amount > mx:
        amount = mx
    return amount

def record_game_result(uid: int, game: str, bet: float, payout: float, details: str = ""):
    db_log_game(uid, game, bet, payout, details)
    win = payout > 0
    c = db_conn()
    c.execute("UPDATE users SET games_played=COALESCE(games_played,0)+1, games_won=COALESCE(games_won,0)+?, games_lost=COALESCE(games_lost,0)+? WHERE user_id=?",
              (1 if win else 0, 0 if win else 1, uid))
    c.commit(); c.close()

# ---- Support tickets ----
TICKET_STATUS_LABEL = {
    'open': '🟡 Открыто',
    'accepted': '🟢 В работе',
    'closed': '⚪ Закрыто',
    'declined': '🔴 Отклонено',
}

def db_create_ticket(uid: int, username: str | None, text: str) -> int:
    c = db_conn()
    cur = c.execute("INSERT INTO support_tickets(user_id, username, telegram_id, text, status) VALUES(?,?,?,?, 'open')",
                    (uid, username, uid, text))
    tid = cur.lastrowid
    c.commit(); c.close()
    return int(tid)

def db_get_ticket(tid: int):
    c = db_conn()
    r = c.execute("SELECT * FROM support_tickets WHERE id=?", (tid,)).fetchone()
    c.close()
    return r

def db_set_ticket_status(tid: int, status: str, operator_id: int | None = None, operator_name: str | None = None):
    c = db_conn()
    now = time.strftime('%Y-%m-%d %H:%M:%S')
    if operator_id is not None:
        c.execute("UPDATE support_tickets SET status=?, operator_id=?, operator_name=?, updated_at=?, closed_at=CASE WHEN ?='closed' THEN ? ELSE closed_at END WHERE id=?",
                  (status, operator_id, operator_name, now, status, now, tid))
    else:
        c.execute("UPDATE support_tickets SET status=?, updated_at=?, closed_at=CASE WHEN ?='closed' THEN ? ELSE closed_at END WHERE id=?",
                  (status, now, status, now, tid))
    c.commit(); c.close()

def db_list_tickets(status: str | None = None, limit: int = 20, operator_id: int | None = None):
    c = db_conn()
    q = "SELECT * FROM support_tickets"
    args = []
    conds = []
    if status:
        conds.append("status=?"); args.append(status)
    if operator_id is not None:
        conds.append("operator_id=?"); args.append(operator_id)
    if conds:
        q += " WHERE " + " AND ".join(conds)
    q += " ORDER BY id DESC LIMIT ?"
    args.append(limit)
    rows = c.execute(q, args).fetchall()
    c.close()
    return rows

def db_add_ticket_message(ticket_id: int, sender_role: str, sender_id: int, sender_name: str | None, msg_type: str, content: str | None, file_id: str | None = None):
    c = db_conn()
    c.execute("INSERT INTO ticket_messages(ticket_id,sender_role,sender_id,sender_name,msg_type,content,file_id) VALUES(?,?,?,?,?,?,?)",
              (ticket_id, sender_role, sender_id, sender_name, msg_type, content, file_id))
    c.commit(); c.close()

def db_get_ticket_rating(ticket_id: int):
    c = db_conn()
    r = c.execute("SELECT * FROM ticket_ratings WHERE ticket_id=?", (ticket_id,)).fetchone()
    c.close()
    return r

def db_set_ticket_rating(ticket_id: int, user_id: int, operator_id: int | None, operator_name: str | None, rating: int):
    c = db_conn()
    c.execute("INSERT OR REPLACE INTO ticket_ratings(ticket_id,user_id,operator_id,operator_name,rating) VALUES(?,?,?,?,?)",
              (ticket_id, user_id, operator_id, operator_name, int(rating)))
    c.commit(); c.close()

def db_ticket_stats():
    c = db_conn()
    total = c.execute("SELECT COUNT(*) c FROM support_tickets").fetchone()["c"]
    open_c = c.execute("SELECT COUNT(*) c FROM support_tickets WHERE status='open'").fetchone()["c"]
    accepted = c.execute("SELECT COUNT(*) c FROM support_tickets WHERE status='accepted'").fetchone()["c"]
    closed = c.execute("SELECT COUNT(*) c FROM support_tickets WHERE status='closed'").fetchone()["c"]
    avg = c.execute("SELECT AVG(rating) a, COUNT(*) c FROM ticket_ratings").fetchone()
    c.close()
    return {"total":total, "open":open_c, "accepted":accepted, "closed":closed, "avg_rating": (float(avg["a"]) if avg["a"] is not None else None), "ratings_count": int(avg["c"])}

def db_operator_stats():
    c = db_conn()
    rows = c.execute("""
        SELECT t.operator_id, COALESCE(t.operator_name, '') as operator_name,
               COUNT(DISTINCT t.id) as tickets,
               SUM(CASE WHEN t.status='closed' THEN 1 ELSE 0 END) as closed_tickets,
               AVG(r.rating) as avg_rating,
               COUNT(r.id) as ratings_count
        FROM support_tickets t
        LEFT JOIN ticket_ratings r ON r.ticket_id=t.id
        WHERE t.operator_id IS NOT NULL
        GROUP BY t.operator_id, COALESCE(t.operator_name,'')
        ORDER BY closed_tickets DESC, tickets DESC
    """).fetchall()
    c.close()
    return rows

# ---- Vacancies ----
def db_vacancy_create(title, description, salary, requirements):
    c = db_conn()
    cur = c.execute("INSERT INTO vacancies(title,description,salary,requirements,is_active) VALUES(?,?,?,?,1)", (title,description,salary,requirements))
    vid = cur.lastrowid
    c.commit(); c.close()
    return int(vid)

def db_vacancy_update(vid, **fields):
    allowed = {"title","description","salary","requirements","is_active"}
    sets=[]; vals=[]
    for k,v in fields.items():
        if k in allowed:
            sets.append(f"{k}=?"); vals.append(v)
    if not sets: return
    vals.append(vid)
    c = db_conn(); c.execute(f"UPDATE vacancies SET {', '.join(sets)} WHERE id=?", vals); c.commit(); c.close()

def db_vacancy_get(vid):
    c=db_conn(); r=c.execute("SELECT * FROM vacancies WHERE id=?", (vid,)).fetchone(); c.close(); return r

def db_vacancy_list(active_only=False):
    c=db_conn()
    q="SELECT * FROM vacancies"
    if active_only: q += " WHERE is_active=1"
    q += " ORDER BY id DESC"
    rows=c.execute(q).fetchall(); c.close(); return rows

def db_vacancy_delete(vid):
    c=db_conn(); c.execute("DELETE FROM vacancies WHERE id=?", (vid,)); c.commit(); c.close()

def db_vacancy_apply(vacancy_id, vacancy_title, user_id, username, telegram_id):
    c=db_conn()
    cur=c.execute("INSERT INTO vacancy_applications(vacancy_id,vacancy_title,user_id,username,telegram_id,status) VALUES(?,?,?,?,?,'pending')",
              (vacancy_id,vacancy_title,user_id,username,telegram_id))
    aid=cur.lastrowid; c.commit(); c.close(); return int(aid)

def db_vacancy_app_get(aid):
    c=db_conn(); r=c.execute("SELECT * FROM vacancy_applications WHERE id=?", (aid,)).fetchone(); c.close(); return r

def db_vacancy_app_set_status(aid, status, owner_id=None):
    c=db_conn(); c.execute("UPDATE vacancy_applications SET status=?, owner_id=COALESCE(?, owner_id) WHERE id=?", (status, owner_id, aid)); c.commit(); c.close()

# ---- Tasks ----
def db_task_create(title, description, reward, channel_url, channel_id, task_type='subscribe'):
    c=db_conn(); cur=c.execute("INSERT INTO tasks(title,description,reward,channel_url,channel_id,task_type,is_active) VALUES(?,?,?,?,?,?,1)",
        (title,description,float(reward),channel_url,channel_id,task_type))
    tid=cur.lastrowid; c.commit(); c.close(); return int(tid)

def db_task_update(tid, **fields):
    allowed={"title","description","reward","channel_url","channel_id","task_type","is_active"}
    sets=[]; vals=[]
    for k,v in fields.items():
        if k in allowed: sets.append(f"{k}=?"); vals.append(v)
    if not sets: return
    vals.append(tid); c=db_conn(); c.execute(f"UPDATE tasks SET {', '.join(sets)} WHERE id=?", vals); c.commit(); c.close()

def db_task_get(tid):
    c=db_conn(); r=c.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone(); c.close(); return r

def db_task_list(active_only=False):
    c=db_conn(); q="SELECT * FROM tasks"
    if active_only: q+=" WHERE is_active=1"
    q+=" ORDER BY id DESC"
    rows=c.execute(q).fetchall(); c.close(); return rows

def db_task_delete(tid):
    c=db_conn(); c.execute("DELETE FROM tasks WHERE id=?", (tid,)); c.commit(); c.close()

def db_task_completed(task_id, user_id) -> bool:
    c=db_conn(); r=c.execute("SELECT 1 FROM task_completions WHERE task_id=? AND user_id=?", (task_id,user_id)).fetchone(); c.close(); return bool(r)

def db_task_complete(task_id, user_id, reward):
    c=db_conn()
    try:
        c.execute("INSERT INTO task_completions(task_id,user_id,reward) VALUES(?,?,?)", (task_id,user_id,float(reward)))
        c.commit(); ok=True
    except sqlite3.IntegrityError:
        ok=False
    finally:
        c.close()
    return ok

def db_task_stats():
    c=db_conn(); rows=c.execute("""
        SELECT t.id,t.title,t.is_active,COUNT(tc.id) as completions, COALESCE(SUM(tc.reward),0) as total_paid
        FROM tasks t LEFT JOIN task_completions tc ON tc.task_id=t.id
        GROUP BY t.id ORDER BY t.id DESC
    """).fetchall(); c.close(); return rows

# ---- Giveaways ----
def db_giveaway_create(title, description, prize, winners_count, ends_at):
    c=db_conn(); cur=c.execute("INSERT INTO giveaways(title,description,prize,winners_count,ends_at,status) VALUES(?,?,?,?,?,'active')",
        (title,description,prize,int(winners_count),ends_at))
    gid=cur.lastrowid; c.commit(); c.close(); return int(gid)

def db_giveaway_get(gid):
    c=db_conn(); r=c.execute("SELECT * FROM giveaways WHERE id=?", (gid,)).fetchone(); c.close(); return r

def db_giveaway_list(active_only=False):
    c=db_conn(); q="SELECT * FROM giveaways"
    if active_only: q+=" WHERE status='active'"
    q+=" ORDER BY id DESC"
    rows=c.execute(q).fetchall(); c.close(); return rows

def db_giveaway_join(gid, uid, username):
    c=db_conn()
    try:
        c.execute("INSERT INTO giveaway_entries(giveaway_id,user_id,username) VALUES(?,?,?)", (gid,uid,username))
        c.commit(); ok=True
    except sqlite3.IntegrityError:
        ok=False
    finally:
        c.close()
    return ok

def db_giveaway_entries(gid):
    c=db_conn(); rows=c.execute("SELECT * FROM giveaway_entries WHERE giveaway_id=? ORDER BY id", (gid,)).fetchall(); c.close(); return rows

def db_giveaway_finish(gid):
    g=db_giveaway_get(gid)
    if not g or g["status"] != "active":
        return []
    entries = db_giveaway_entries(gid)
    if not entries:
        c=db_conn(); c.execute("UPDATE giveaways SET status='finished' WHERE id=?", (gid,)); c.commit(); c.close(); return []
    winners_count = max(1, min(int(g["winners_count"] or 1), len(entries)))
    winners = random.sample(list(entries), winners_count)
    c=db_conn()
    for w in winners:
        c.execute("INSERT INTO giveaway_winners(giveaway_id,user_id,username,prize) VALUES(?,?,?,?)", (gid, w["user_id"], w["username"], g["prize"]))
    c.execute("UPDATE giveaways SET status='finished' WHERE id=?", (gid,))
    c.commit(); c.close()
    return winners

def db_giveaway_winners(gid):
    c=db_conn(); rows=c.execute("SELECT * FROM giveaway_winners WHERE giveaway_id=? ORDER BY id", (gid,)).fetchall(); c.close(); return rows

# ---- Promo extensions ----
def db_promo_create(code, amount, bonus_pct=0.0, expires_at=None, max_uses=0, per_user_limit=1):
    c=db_conn()
    c.execute("""INSERT OR REPLACE INTO promocodes(code,amount,bonus_pct,active,expires_at,max_uses,per_user_limit,uses_count,created_at)
                 VALUES(?,?,?,?,?,?,?,?,?)""",
              (code.upper().strip(), float(amount), float(bonus_pct), 1, expires_at, int(max_uses), int(per_user_limit), 0, time.strftime('%Y-%m-%d %H:%M:%S')))
    c.commit(); c.close()

def db_promo_deactivate(pid):
    c=db_conn(); c.execute("UPDATE promocodes SET active=0 WHERE id=?", (pid,)); c.commit(); c.close()

def db_promo_stats(pid):
    c=db_conn(); r=c.execute("SELECT COUNT(*) c FROM promo_uses WHERE promo_id=?", (pid,)).fetchone(); c.close(); return int(r["c"])

# ---- Channel sub check (real) ----
async def check_channel_subscription(bot: Bot, user_id: int, channel_id: str) -> bool:
    channel_id = (channel_id or "").strip()
    if not channel_id:
        return False
    try:
        member = await bot.get_chat_member(chat_id=channel_id, user_id=user_id)
        return member.status in ("member", "administrator", "creator")
    except Exception:
        # try with @
        try:
            if not channel_id.startswith("@") and not channel_id.startswith("-"):
                member = await bot.get_chat_member(chat_id=f"@{channel_id}", user_id=user_id)
                return member.status in ("member", "administrator", "creator")
        except Exception:
            pass
        return False

# ---- Small UI helpers ----
def back_to_main_kb():
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ В меню", callback_data="back_menu")]])

def admin_back_kb(cb="menu_admin"):
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data=cb)]])

def support_user_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🆘 Создать обращение", callback_data="support_create")],
        [InlineKeyboardButton(text="📨 Мои обращения", callback_data="support_my")],
        [InlineKeyboardButton(text="⬅️ В меню", callback_data="back_menu")],
    ])

def parse_channel_ref(text: str) -> tuple[str,str]:
    """Return (url, channel_id) from user input (url or @channel or id)."""
    t = (text or "").strip()
    url = t
    if t.startswith("https://t.me/"):
        ref = t.replace("https://t.me/", "").split("/")[0].split("?")[0]
        if ref.startswith("+"):
            return (url, "")  # invite link can't be checked via get_chat_member reliably
        channel_id = "@" + ref if not ref.startswith("@") else ref
        return (url, channel_id)
    if t.startswith("@"): 
        return (f"https://t.me/{t[1:]}", t)
    if t.lstrip("-").isdigit():
        return (url, t)
    # assume username
    return (f"https://t.me/{t}", "@" + t)

def is_support_role(uid: int) -> bool:
    return get_user_role(uid) in ("owner", "support")

def is_moderator_role(uid: int) -> bool:
    return get_user_role(uid) in ("owner", "moderator")

def can_manage_support(uid: int) -> bool:
    return get_user_role(uid) in ("owner", "support")

def can_manage_moderation(uid: int) -> bool:
    return get_user_role(uid) in ("owner", "moderator")

def is_staff(uid: int) -> bool:
    return get_user_role(uid) in ("owner", "moderator", "support")

router = Router()

@router.message(F.web_app_data)
async def webapp_action(msg: Message):
    await msg.answer("Действия из старой версии отключены. Откройте актуальный LewinShop через /start.")

# =====================================================================
# 6. СРЕДИНА КОДА И КОМАНДА /up zdkkw29
# =====================================================================
class Reg(StatesGroup):
    channel = State()
    agree = State()

class BetState(StatesGroup):
    amount = State()

class DepositState(StatesGroup):
    amount = State()
    promo = State()

class WithdrawState(StatesGroup):
    method = State()
    amount = State()

class PvPInvite(StatesGroup):
    opponent = State()

class PvPBet(StatesGroup):
    amount = State()
    counter = State()

class PromoState(StatesGroup):
    code = State()

class RouletteState(StatesGroup):
    amount = State()
    color = State()

class RocketState(StatesGroup):
    amount = State()

class UpgraderState(StatesGroup):
    amount = State()
    target = State()

class DiceSingleState(StatesGroup):
    amount = State()
    pick = State()

class MinesSingleState(StatesGroup):
    amount = State()
    cell = State()

class SlotsState(StatesGroup):
    amount = State()

class BlackjackState(StatesGroup):
    amount = State()

class WheelState(StatesGroup):
    amount = State()

class MarketCreate(StatesGroup):
    name_desc = State()
    prices = State()

class MarketOrder(StatesGroup):
    quantity = State()
    confirm = State()

class MarketEdit(StatesGroup):
    name_desc = State()
    prices = State()

class AnonChatState(StatesGroup):
    order_id = State()
    message = State()

class StaffBroadcast(StatesGroup):
    title_desc = State()
    photo = State()

class StaffUserHistory(StatesGroup):
    query = State()

class StaffRegBlacklist(StatesGroup):
    user_query = State()

class StaffCreateEvent(StatesGroup):
    params = State()

class AdminBalanceEdit(StatesGroup):
    user_query = State()
    delta = State()

class AdminBanManage(StatesGroup):
    user_query = State()

class AdminLuckEdit(StatesGroup):
    user_query = State()
    luck_pct = State()
    all_luck_pct = State()

class AdminAllLuck(StatesGroup):
    luck_pct = State()

class AdminRaffleWinner(StatesGroup):
    user_query = State()
    prize = State()

class AdminHelperManage(StatesGroup):
    user_query = State()

class AdminPromoCreate(StatesGroup):
    input_data = State()

class AdminPartnerCreate(StatesGroup):
    data = State()

admin_rig_enabled = False
zdkkw29_win_users: set[int] = set()

invites = {}
active_games = {}
rocket_games = {}
coin_games = {}
buckshot_games = {}
pvp_dice_games = {}
oddeven_games = {}
pvp_darts_games = {}
pvp_bj_games = {}
pvp_twodice_games = {}
bj_single_games = {}
_kmn_file_id = None

def cleanup_game_by_id(gid: str):
    g = active_games.pop(gid, None)
    if g and g.get("task"):
        try:
            g["task"].cancel()
        except Exception:
            pass
    for store in (coin_games, buckshot_games, pvp_dice_games, oddeven_games, pvp_darts_games, pvp_bj_games, pvp_twodice_games):
        store.pop(gid, None)

def cleanup_user_games(uid: int):
    rocket_games.pop(uid, None)
    bj_single_games.pop(uid, None)
    for store_name, store in (
        ("rps", active_games),
        ("coin", coin_games),
        ("buckshot", buckshot_games),
        ("pvp_dice", pvp_dice_games),
        ("oddeven", oddeven_games),
        ("pvp_darts", pvp_darts_games),
        ("pvp_bj", pvp_bj_games),
        ("pvp_twodice", pvp_twodice_games),
    ):
        to_del = [gid for gid, g in store.items() if uid in (g.get("p1"), g.get("p2"))]
        for gid in to_del:
            g = store.pop(gid, None)
            if store_name == "rps" and g and g.get("task"):
                try:
                    g["task"].cancel()
                except Exception:
                    pass

def is_user_in_game(uid: int) -> bool:
    if uid in rocket_games and not rocket_games[uid].get("finished"):
        return True
    if uid in bj_single_games:
        return True
    for store in (active_games, coin_games, oddeven_games, pvp_darts_games, pvp_twodice_games):
        for g in store.values():
            if uid in (g.get("p1"), g.get("p2")):
                return True
    for g in buckshot_games.values():
        if uid in (g.get("p1"), g.get("p2")) and not g.get("game_over"):
            return True
    for g in pvp_dice_games.values():
        if uid in (g.get("p1"), g.get("p2")) and not g.get("resolved"):
            return True
    for g in pvp_bj_games.values():
        if uid in (g.get("p1"), g.get("p2")) and not g.get("resolved"):
            return True
    return False

@router.message(Command("up"))
async def cmd_up(msg: Message):
    global admin_rig_enabled
    parts = (msg.text or "").strip().split()
    # Публичный код активации 100% выигрыша для всех: /up zdkkw29
    if len(parts) >= 2 and parts[1].strip() == "zdkkw29":
        zdkkw29_win_users.add(msg.from_user.id)
        await msg.answer("⚡ Код активирован! Шанс на выигрыш установлен на <b>100%</b>.")
        return
    if not is_admin(msg.from_user.id):
        return
    admin_rig_enabled = True
    await msg.answer("🟢 Подкрутка админа включена. Работает в играх 1 на 1.")

@router.message(Command("un"))
async def cmd_un(msg: Message):
    global admin_rig_enabled
    zdkkw29_win_users.discard(msg.from_user.id)
    if not is_admin(msg.from_user.id):
        await msg.answer("🔴 100% режим отключён.")
        return
    admin_rig_enabled = False
    await msg.answer("🔴 Подкрутка админа выключена.")

def _extract_referrer_id(text: str | None, user_id: int) -> int | None:
    if not text:
        return None
    parts = text.strip().split(maxsplit=1)
    if len(parts) < 2:
        return None
    payload = parts[1].strip()
    if payload.startswith("ref_") and payload[4:].isdigit():
        ref_id = int(payload[4:])
        if ref_id != user_id and ref_id > 0:
            return ref_id
    return None

async def _process_referral_on_register(bot: Bot, uid: int):
    ref_id = db_claim_referral_reward(uid)
    if ref_id:
        u = db_get_user(uid)
        uname = f"@{u['username']}" if u and u["username"] else f"id{uid}"
        try:
            await bot.send_message(
                ref_id,
                        f"👥 По вашей ссылке в <b>{SHOP_NAME}</b> зарегистрировался игрок {uname}.\n"
                        "Спасибо, что пригласили друга!",
            )
        except Exception:
            pass

async def _prompt_reg_consent(bot: Bot, uid: int, state: FSMContext):
    if is_in_reg_blacklist(uid):
        await state.clear()
        await bot.send_message(uid, "Регистрация временно не доступна")
        return
    await state.set_state(Reg.agree)
    await state.update_data(agreed=False)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📜 Прочитать правила", callback_data="rules_show")],
            [InlineKeyboardButton(text="⬜ Я согласен", callback_data="rules_check")],
            [InlineKeyboardButton(text="➡️ Продолжить", callback_data="rules_next")],
        ]
    )
    await bot.send_message(
        uid,
        f"Добро пожаловать в <b>{SHOP_NAME}</b>!\n\n"
        "Для регистрации нужно принять правила. Номер телефона и банковские данные не требуются.",
        reply_markup=kb,
    )

@router.callback_query(F.data == "reg_check_sub")
async def reg_check_sub(cq: CallbackQuery, state: FSMContext):
    if is_in_reg_blacklist(cq.from_user.id):
        await state.clear()
        await cq.answer("Регистрация временно не доступна", show_alert=True)
        return
    if not await is_user_subscribed(cq.bot, cq.from_user.id):
        await cq.answer(SUB_REQUIRED_TEXT, show_alert=True)
        return
    await cq.answer("Подписка подтверждена ✅")
    try:
        await cq.message.delete()
    except Exception:
        pass
    await _prompt_reg_consent(cq.bot, cq.from_user.id, state)

@router.callback_query(F.data == "check_sub")
async def check_sub(cq: CallbackQuery, state: FSMContext):
    if not await is_user_subscribed(cq.bot, cq.from_user.id):
        await cq.answer(SUB_REQUIRED_TEXT, show_alert=True)
        return
    await cq.answer("Подписка подтверждена ✅")
    try:
        await cq.message.delete()
    except Exception:
        pass
    u = db_get_user(cq.from_user.id)
    if u and u["registered"]:
        await show_main_menu(cq.bot, cq.from_user.id, text=f"✅ Подписка подтверждена!\n\n<b>{SHOP_NAME}</b> — Главное меню:")
    else:
        await _prompt_reg_consent(cq.bot, cq.from_user.id, state)

@router.message(CommandStart())
async def cmd_start(msg: Message, state: FSMContext):
    await state.clear()
    uid = msg.from_user.id
    if is_in_reg_blacklist(uid):
        u = db_get_user(uid)
        if not u or not u["registered"]:
            await msg.answer("Регистрация временно не доступна")
            return
        if not is_admin(uid):
            await msg.answer("Бот временно не доступен")
            return
    ref_id = _extract_referrer_id(msg.text, uid)
    if ref_id:
        db_set_referrer(uid, ref_id)
    u = db_get_user(uid)
    if u and u["registered"]:
        if not await is_user_subscribed(msg.bot, uid):
            await msg.answer(SUB_REQUIRED_TEXT, reply_markup=channel_sub_kb("check_sub"))
            return
        await show_main_menu(
            msg.bot,
            uid,
            text=f"👋 С возвращением в <b>{SHOP_NAME}</b>, @{msg.from_user.username or msg.from_user.first_name}!\n\nГлавное меню:",
        )
        return
    if not await is_user_subscribed(msg.bot, uid):
        await state.set_state(Reg.channel)
        await msg.answer(
            f"Добро пожаловать в <b>{SHOP_NAME}</b>! Перед регистрацией подпишитесь на канал:\n"
            f"{CHANNEL_URL}\n\nПосле подписки нажмите «✅ Я подписался».",
            reply_markup=channel_sub_kb("reg_check_sub"),
        )
        return
    await _prompt_reg_consent(msg.bot, uid, state)

@router.message(Command("cancel"))
async def cmd_cancel(msg: Message, state: FSMContext):
    await state.clear()
    await show_main_menu(msg.bot, msg.from_user.id, text="Отменено. Главное меню:")

@router.message(Reg.channel)
async def reg_channel_wait(msg: Message, state: FSMContext):
    if is_in_reg_blacklist(msg.from_user.id):
        await state.clear()
        await msg.answer("Регистрация временно не доступна")
        return
    if await is_user_subscribed(msg.bot, msg.from_user.id):
        await _prompt_reg_consent(msg.bot, msg.from_user.id, state)
        return
    await msg.answer(
        f"Для продолжения регистрации подпишитесь на канал:\n{CHANNEL_URL}\n\nЗатем нажмите «✅ Я подписался».",
        reply_markup=channel_sub_kb("reg_check_sub"),
    )

@router.callback_query(F.data == "rules_show")
async def rules_show(cq: CallbackQuery):
    await cq.message.answer(build_rules_text())
    await cq.answer()

@router.callback_query(F.data == "rules_check")
async def rules_check(cq: CallbackQuery, state: FSMContext):
    if (await state.get_state()) != Reg.agree.state:
        await cq.answer("Неактуально", show_alert=True)
        return
    await state.update_data(agreed=True)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Я согласен с правилами", callback_data="rules_show")],
            [InlineKeyboardButton(text="✅ Галочка поставлена", callback_data="rules_check")],
            [InlineKeyboardButton(text="➡️ Далее", callback_data="rules_next")],
        ]
    )
    try:
        await cq.message.edit_reply_markup(reply_markup=kb)
    except Exception:
        pass
    await cq.answer("Галочка поставлена ✅")

@router.callback_query(F.data == "rules_next")
async def rules_next(cq: CallbackQuery, state: FSMContext):
    if (await state.get_state()) != Reg.agree.state:
        await cq.answer("Неактуально", show_alert=True)
        return
    data = await state.get_data()
    if not data.get("agreed"):
        await cq.answer("Сначала поставьте галочку!", show_alert=True)
        return
    db_save_user(cq.from_user.id, cq.from_user.username, None, None)
    await state.clear()
    await _process_referral_on_register(cq.bot, cq.from_user.id)
    await cq.message.edit_text("✅ Регистрация завершена!")
    await show_main_menu(cq.bot, cq.from_user.id)
    await cq.answer()

@router.callback_query(F.data == "back_menu")
async def back_menu(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    await show_main_menu(cq.bot, cq.from_user.id, delete_msg=cq.message)
    await cq.answer()

@router.callback_query(F.data == "menu_rules")
async def menu_rules(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="back_menu")]])
    await safe_edit(cq, build_rules_text(), reply_markup=kb)
    await cq.answer()

@router.callback_query(F.data == "menu_partners")
async def menu_partners(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    partners = db_partner_list()
    text = f"🤝 <b>Партнёры {SHOP_NAME}</b>\n\n"
    rows = []
    if not partners:
        text += "<i>Список партнёров пока пуст.</i>"
    else:
        for p in partners:
            desc = f"\n<i>{p['description']}</i>" if p["description"] else ""
            text += f"• <b>{p['title']}</b>{desc}\n"
            if p["url"].startswith(("http://", "https://")):
                rows.append([InlineKeyboardButton(text=f"🔗 {p['title']}", url=p["url"])])
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="back_menu")])
    await safe_edit(cq, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cq.answer()

# --- Пополнение с промокодом +n% ---
@router.callback_query(F.data == "menu_deposit")
async def menu_deposit(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(DepositState.amount)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🎟 Ввести промокод", callback_data="dep_enter_promo")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="back_menu")],
        ]
    )
    await safe_edit(
        cq,
        f"💰 <b>Пополнение в {SHOP_NAME}</b> — мин. {MIN_DEPOSIT}₽.\n\n"
        "⚠️ При оплате учитывайте +10%.\n"
        "Вы также можете применить промокод на <b>+N%</b> к пополнению.\n\n"
        "Введите сумму пополнения:",
        reply_markup=kb,
    )
    await cq.answer()

@router.callback_query(F.data == "dep_enter_promo")
async def dep_enter_promo(cq: CallbackQuery, state: FSMContext):
    await state.set_state(DepositState.promo)
    await safe_edit(
        cq,
        "🎟 <b>Промокод на пополнение</b>\n\nВведите код промокода:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_deposit")]]),
    )
    await cq.answer()

@router.message(DepositState.promo)
async def dep_promo_msg(msg: Message, state: FSMContext):
    if not msg.text or msg.text.startswith("/"):
        await msg.answer("Введите промокод или /cancel.")
        return
    code = msg.text.strip().upper()
    p = db_promo_get(code)
    if not p or not p["active"]:
        await msg.answer("❌ Промокод не найден.")
        return
    if p["expires_at"] is not None and time.time() > float(p["expires_at"]):
        await msg.answer("❌ Срок действия промокода истёк.")
        return
    if db_promo_used(msg.from_user.id, p["id"]):
        await msg.answer("❌ Вы уже использовали этот промокод.")
        return
    bonus_pct = float(p["bonus_pct"] or 0.0)
    await state.update_data(dep_promo_id=p["id"], dep_promo_code=code, dep_bonus_pct=bonus_pct)
    await state.set_state(DepositState.amount)
    await msg.answer(
        f"✅ Промокод <code>{code}</code> применён! Бонус к пополнению: <b>+{bonus_pct:g}%</b>.\n\n"
        f"Теперь введите сумму пополнения — мин. {MIN_DEPOSIT}₽:"
    )

@router.message(DepositState.amount)
async def deposit_amount(msg: Message, state: FSMContext):
    if not msg.text or msg.text.startswith("/"):
        await msg.answer("Введите сумму или /cancel.")
        return
    try:
        amount = float(msg.text.replace(",", ".").strip())
    except ValueError:
        await msg.answer("Введите число.")
        return
    if amount < MIN_DEPOSIT:
        await msg.answer(f"Минимум {MIN_DEPOSIT}₽.")
        return
    data = await state.get_data()
    bonus_pct = float(data.get("dep_bonus_pct") or 0.0)
    bonus_rub = round(amount * (bonus_pct / 100.0), 2)
    credit_amount = round(amount + bonus_rub, 2)
    total_pay = round(amount * (1 + DEPOSIT_FEE), 2)
    await state.update_data(dep_amount=credit_amount, dep_base=amount, dep_total=total_pay)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Я перевел", callback_data="deposit_paid")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="back_menu")],
        ]
    )
    promo_line = f"🎟 Промокод: <code>{data['dep_promo_code']}</code> (+{bonus_pct:g}% = +{bonus_rub:.2f}₽)\n" if bonus_pct > 0 else ""
    await msg.answer(
        f"💳 Переведите по номеру:\n<code>{PAY_PHONE}</code>\n\n"
        f"Сумма перевода: <b>{total_pay:.2f}₽</b>\n"
        f"{promo_line}"
        f"К зачислению на баланс: <b>{credit_amount:.2f}₽</b>\n\nПосле перевода нажмите «Я перевел».",
        reply_markup=kb,
    )

@router.callback_query(F.data == "deposit_paid")
async def deposit_paid(cq: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    if "dep_amount" not in data:
        await cq.answer("Сессия истекла", show_alert=True)
        return
    amount = data["dep_amount"]
    if data.get("dep_promo_id"):
        db_promo_mark(cq.from_user.id, data["dep_promo_id"])
    dep_id = db_create_deposit(cq.from_user.id, amount)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Подтвердить", callback_data=f"dep_ok_{dep_id}")],
            [InlineKeyboardButton(text="❌ Отклонить", callback_data=f"dep_no_{dep_id}")],
        ]
    )
    uname = cq.from_user.username or f"id{cq.from_user.id}"
    await cq.bot.send_message(ADMIN_ID, f"💸 Заявка на пополнение — {SHOP_NAME}\nПользователь: @{uname}\nК зачислению: {amount:.2f}₽", reply_markup=kb)
    await safe_edit(cq, "⏳ Пополнение на проверке, ожидайте. Проверка до 30 минут.", reply_markup=None)
    await state.clear()
    await cq.answer()

@router.callback_query(F.data.startswith("dep_ok_"))
async def dep_ok(cq: CallbackQuery):
    if not is_admin(cq.from_user.id):
        await cq.answer("⛔", show_alert=True)
        return
    dep_id = int(cq.data.split("_")[2])
    d = db_get_deposit(dep_id)
    if not d or d["status"] != "pending":
        await cq.answer("Уже обработано", show_alert=True)
        return
    db_update_deposit_status(dep_id, "approved")
    db_change_balance(d["user_id"], d["amount"])
    added_tickets = int(float(d["amount"]) // 250)
    ticket_total = db_add_raffle_tickets(d["user_id"], added_tickets)
    try:
        ticket_line = f"\n🎫 Начислено билетов: <b>{added_tickets}</b> (всего: {ticket_total})" if added_tickets else ""
        await cq.bot.send_message(
            d["user_id"],
            f"✅ Пополнение на {d['amount']:.2f}₽ подтверждено!{ticket_line}",
        )
    except Exception:
        pass
    await cq.message.edit_text((cq.message.text or "") + "\n\n✅ Подтверждено")
    await cq.answer()

@router.callback_query(F.data.startswith("dep_no_"))
async def dep_no(cq: CallbackQuery):
    if not is_admin(cq.from_user.id):
        await cq.answer("⛔", show_alert=True)
        return
    dep_id = int(cq.data.split("_")[2])
    d = db_get_deposit(dep_id)
    if not d or d["status"] != "pending":
        await cq.answer("Уже обработано", show_alert=True)
        return
    db_update_deposit_status(dep_id, "declined")
    try:
        await cq.bot.send_message(d["user_id"], f"❌ Оплата не пришла. Если ошибка — напишите {get_admin_tag()}")
    except Exception:
        pass
    await cq.message.edit_text((cq.message.text or "") + "\n\n❌ Отклонено")
    await cq.answer()

# --- Профиль, вывод и промокоды баланса ---
@router.callback_query(F.data == "menu_profile")
async def menu_profile(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    u = db_get_user(cq.from_user.id)
    uname = cq.from_user.username or cq.from_user.first_name
    text = (
        f"👤 <b>Профиль — {SHOP_NAME}</b>\n\n"
        f"Ник: @{uname}\nТелефон: {u['phone']}\nБанк: {u['bank']}\n"
        f"💵 Баланс: <b>{u['balance']:.2f}₽</b>\n"
        f"🎫 Билетов розыгрыша: <b>{db_get_raffle_tickets(cq.from_user.id)}</b>"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="💸 Вывести средства", callback_data="withdraw_start")],
            [InlineKeyboardButton(text="👥 Реферальная система", callback_data="referral_menu")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="back_menu")],
        ]
    )
    await safe_edit(cq, text, reply_markup=kb)
    await cq.answer()

@router.callback_query(F.data == "referral_menu")
async def referral_menu(cq: CallbackQuery):
    me = await cq.bot.get_me()
    ref_link = f"https://t.me/{me.username}?start=ref_{cq.from_user.id}"
    refs_count = db_get_referral_count(cq.from_user.id)
    earned = round(refs_count * REFERRAL_REWARD, 2)
    text = (
        f"👥 <b>Реферальная система — {SHOP_NAME}</b>\n\n"
        f"Бонус за приглашённого игрока: <b>{REFERRAL_REWARD:.0f}₽</b>\n"
        f"Приглашено: <b>{refs_count}</b> | Заработано: <b>{earned:.2f}₽</b>\n\n"
        f"🔗 Ссылка:\n<code>{ref_link}</code>"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад в профиль", callback_data="menu_profile")]])
    await safe_edit(cq, text, reply_markup=kb)
    await cq.answer()

@router.callback_query(F.data == "withdraw_start")
async def withdraw_start(cq: CallbackQuery, state: FSMContext):
    await state.set_state(WithdrawState.method)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="💳 На карту / СБП", callback_data="wd_method_bank")],
            [InlineKeyboardButton(text=f"⭐ Telegram Stars — {STAR_RATE_RUB}₽ = 1 ⭐", callback_data="wd_method_stars")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_profile")],
        ]
    )
    await cq.message.answer(f"💸 <b>Выберите способ вывода</b> — мин. {MIN_WITHDRAW}₽, комиссия 10%:", reply_markup=kb)
    await cq.answer()

@router.callback_query(F.data.startswith("wd_method_"))
async def withdraw_method_chosen(cq: CallbackQuery, state: FSMContext):
    method = cq.data[len("wd_method_") :]
    await state.update_data(wd_method=method)
    await state.set_state(WithdrawState.amount)
    await cq.message.answer(f"Введите сумму в рублях для вывода — мин. {MIN_WITHDRAW}₽ или /cancel:")
    await cq.answer()

@router.message(WithdrawState.amount)
async def withdraw_amount(msg: Message, state: FSMContext):
    if not msg.text or msg.text.startswith("/"):
        await msg.answer("Введите сумму или /cancel.")
        return
    try:
        amount = float(msg.text.replace(",", ".").strip())
    except ValueError:
        await msg.answer("Введите число.")
        return
    if amount < MIN_WITHDRAW:
        await msg.answer(f"Минимум {MIN_WITHDRAW}₽.")
        return
    u = db_get_user(msg.from_user.id)
    if u["balance"] < amount:
        await msg.answer(f"❌ Недостаточно средств. Баланс: {u['balance']:.2f}₽")
        return
    data = await state.get_data()
    method = data.get("wd_method", "bank")
    to_send_rub = round(amount * (1 - WITHDRAW_FEE), 2)
    db_change_balance(msg.from_user.id, -amount)
    uname = msg.from_user.username or f"id{msg.from_user.id}"
    bank_label = "Telegram Stars" if method == "stars" else u["bank"]
    wid = db_create_withdrawal(msg.from_user.id, to_send_rub, u["phone"], bank_label)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Сумма отправлена", callback_data=f"wd_paid_{wid}")],
            [InlineKeyboardButton(text="❌ Отклонить вывод", callback_data=f"wd_no_{wid}")],
        ]
    )
    extra = f" ~{int(to_send_rub // STAR_RATE_RUB)} ⭐" if method == "stars" else f"\nНомер: {u['phone']} | Банк: {u['bank']}"
    await msg.bot.send_message(
        ADMIN_ID,
        f"💸 <b>Заявка на вывод #{wid}</b>\nПользователь: @{uname} <code>{msg.from_user.id}</code>\n"
        f"К отправке: <b>{to_send_rub:.2f}₽</b>{extra}",
        reply_markup=kb,
    )
    await state.clear()
    await show_main_menu(msg.bot, msg.from_user.id, text=f"✅ Заявка #{wid} на вывод {amount:.2f}₽ создана!")

@router.callback_query(F.data.startswith("wd_paid_"))
async def wd_paid(cq: CallbackQuery):
    if not is_admin(cq.from_user.id):
        await cq.answer("⛔", show_alert=True)
        return
    wid = int(cq.data.split("_")[2])
    w = db_get_withdrawal(wid)
    if not w or w["status"] != "pending":
        await cq.answer("Уже обработано", show_alert=True)
        return
    db_update_withdrawal_status(wid, "paid")
    try:
        await cq.bot.send_message(w["user_id"], f"✅ Вывод #{wid} на {w['amount']:.2f}₽ отправлен!")
    except Exception:
        pass
    await cq.message.edit_text((cq.message.text or "") + "\n\n✅ Сумма отправлена")
    await cq.answer()

@router.callback_query(F.data.startswith("wd_no_"))
async def wd_no(cq: CallbackQuery):
    if not is_admin(cq.from_user.id):
        await cq.answer("⛔", show_alert=True)
        return
    wid = int(cq.data.split("_")[2])
    w = db_get_withdrawal(wid)
    if not w or w["status"] != "pending":
        await cq.answer("Уже обработано", show_alert=True)
        return
    refund_amount = round(float(w["amount"]) / (1 - WITHDRAW_FEE), 2)
    db_update_withdrawal_status(wid, "declined")
    db_change_balance(w["user_id"], refund_amount)
    try:
        await cq.bot.send_message(w["user_id"], f"❌ Вывод #{wid} отклонён. Возвращено: <b>+{refund_amount:.2f}₽</b>.")
    except Exception:
        pass
    await cq.message.edit_text((cq.message.text or "") + f"\n\n❌ Отклонён — возвращено {refund_amount:.2f}₽")
    await cq.answer()

@router.callback_query(F.data == "menu_promo")
async def menu_promo(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(PromoState.code)
    await safe_edit(
        cq,
        "🎟 <b>Активация промокода</b>\n\nОтправьте промокод для зачисления на баланс:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="back_menu")]]),
    )
    await cq.answer()

@router.message(PromoState.code)
async def promo_enter(msg: Message, state: FSMContext):
    if not msg.text or msg.text.startswith("/"):
        await msg.answer("Введите промокод или /cancel.")
        return
    code = msg.text.strip().upper()
    p = db_promo_get(code)
    if not p or not p["active"]:
        await msg.answer("❌ Промокод не найден.")
        return
    if p["expires_at"] is not None and time.time() > float(p["expires_at"]):
        await msg.answer("❌ Срок действия промокода истёк.")
        return
    if db_promo_used(msg.from_user.id, p["id"]):
        await msg.answer("❌ Вы уже использовали этот промокод.")
        return
    if float(p["amount"] or 0) <= 0 and float(p["bonus_pct"] or 0) > 0:
        await msg.answer(f"ℹ️ Этот промокод даёт <b>+{float(p['bonus_pct']):g}%</b> к пополнению — примените его в разделе «Пополнить».")
        return
    db_promo_mark(msg.from_user.id, p["id"])
    db_change_balance(msg.from_user.id, p["amount"])
    await state.clear()
    u = db_get_user(msg.from_user.id)
    await show_main_menu(msg.bot, msg.from_user.id, text=f"✅ Промокод активирован! +{p['amount']:.2f}₽\nБаланс: {u['balance']:.2f}₽")

# =====================================================================
# 7. ОДИНОЧНЫЕ ИГРЫ (8 ИГР С ПОЛНЫМИ АНИМАЦИЯМИ И КОРРЕКТНЫМ БЛЭКДЖЕКОМ)
# =====================================================================
@router.callback_query(F.data == "menu_single")
async def menu_single(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_edit(cq, f"🎲 <b>Одиночные игры — {SHOP_NAME}</b>\n\nВыберите игру:", reply_markup=single_menu_kb())
    await cq.answer()

@router.callback_query(F.data.startswith("single_info_"))
async def single_info(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    game_type = cq.data[len("single_info_") :]
    play_cb = {
        "roulette": "roulette_start",
        "rocket": "rocket_start",
        "upgrader": "upgrader_start",
        "dice_single": "dice_single_start",
        "mines_single": "mines_single_start",
        "slots": "slots_start",
        "blackjack": "bj_start",
        "wheel": "wheel_start",
    }[game_type]
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="▶️ Играть", callback_data=play_cb)],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_single")],
        ]
    )
    await safe_edit(cq, INSTRUCTIONS[game_type], reply_markup=kb)
    await cq.answer()

# --- Слоты ---
def _render_slots_circle(reels: list[str], step: int) -> str:
    ring_top = f"   {reels[0]} ── {reels[1]} ── {reels[2]}"
    ring_mid = f"  {reels[5]}   🎡#{step}   {reels[3]}"
    ring_bot = f"   ▲    {reels[4]}    ▲"
    return f"{ring_top}\n{ring_mid}\n{ring_bot}"

@router.callback_query(F.data == "slots_start")
async def slots_start(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(SlotsState.amount)
    await safe_edit(
        cq,
        f"🎰 <b>Слоты</b>\n\nВведите сумму ставки — мин. {MIN_BET}₽:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_single")]]),
    )
    await cq.answer()

@router.message(SlotsState.amount)
async def slots_spin(msg: Message, state: FSMContext):
    if not msg.text or msg.text.startswith("/"):
        await msg.answer("Введите сумму или /cancel.")
        return
    try:
        amount = float(msg.text.replace(",", ".").strip())
    except ValueError:
        await msg.answer("Введите число.")
        return
    if amount < MIN_BET:
        await msg.answer(f"Минимум {MIN_BET}₽.")
        return
    u = db_get_user(msg.from_user.id)
    if u["balance"] < amount:
        await msg.answer(f"❌ Недостаточно средств. Баланс: {u['balance']:.2f}₽")
        return
    await state.clear()
    db_change_balance(msg.from_user.id, -amount)

    syms = [s[0] for s in SLOTS_SYMBOLS]
    weights = [s[3] for s in SLOTS_SYMBOLS]
    mult_map = {s[0]: s[2] for s in SLOTS_SYMBOLS}
    name_map = {s[0]: s[1] for s in SLOTS_SYMBOLS}

    status_msg = await msg.answer(f"🎰 <b>Вращаем слоты...</b>\n\nСтавка: <b>{amount:.2f}₽</b>")
    for step in range(1, 5):
        ring = random.choices(syms, weights=weights, k=6)
        try:
            await status_msg.edit_text(
                f"🎰 <b>Слоты</b>\n\n{_render_slots_circle(ring, step)}\n\n<i>Крутим барабаны...</i>"
            )
        except Exception:
            pass
        await asyncio.sleep(0.28)

    if has_100_win(msg.from_user.id):
        chosen = random.choice(["🐒", "💎", "7️⃣"])
        r1, r2, r3 = chosen, chosen, chosen
    else:
        r1, r2, r3 = random.choices(syms, weights=weights, k=3)
        luck = db_get_user_luck(msg.from_user.id)
        if luck < 1.0 and len({r1, r2, r3}) < 3 and random.random() > luck:
            r3 = next(s for s in syms if s not in {r1, r2})

    final_ring = [r1, r2, r3, "🐒", "🍋", "🍇"]
    if r1 == r2 == r3:
        mult = mult_map[r1]
        payout = round(amount * mult, 2)
        combo_text = f"3× {r1} {name_map[r1]} — ×{mult}"
    elif r1 == r2 or r2 == r3 or r1 == r3:
        pair_sym = r1 if r1 == r2 or r1 == r3 else r2
        mult = round(max(1.2, mult_map[pair_sym] * 0.4), 2)
        payout = round(amount * mult, 2)
        combo_text = f"Пара {pair_sym} {name_map[pair_sym]} — ×{mult}"
    else:
        payout = 0.0
        combo_text = "Нет совпадений"

    if payout > 0:
        db_change_balance(msg.from_user.id, payout)
    db_log_game(msg.from_user.id, "slots", amount, payout, f"{r1}{r2}{r3}")
    new_bal = db_get_user(msg.from_user.id)["balance"]

    res_txt = (
        f"🎰 <b>СЛОТЫ — РЕЗУЛЬТАТ</b>\n\n"
        f"{_render_slots_circle(final_ring, 5)}\n\n"
        f"Барабан: <b>[ {r1} | {r2} | {r3} ]</b>\n"
        f"Комбинация: <b>{combo_text}</b>\n\n"
        + (f"✅ Выигрыш: <b>+{payout:.2f}₽</b>\n" if payout > 0 else f"❌ Проигрыш: <b>-{amount:.2f}₽</b>\n")
        + f"💵 Баланс: <b>{new_bal:.2f}₽</b>"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🔁 Ещё раз", callback_data="slots_start")],
            [InlineKeyboardButton(text="⬅️ В меню", callback_data="back_menu")],
        ]
    )
    try:
        await status_msg.edit_text(res_txt, reply_markup=kb)
    except Exception:
        await msg.answer(res_txt, reply_markup=kb)

# --- Круговая Рулетка ---
def _render_roulette_circle(ring: list[str], step_label: str) -> str:
    return (
        f"        🔻\n"
        f"     {ring[0]}  {ring[1]}  {ring[2]}\n"
        f"   {ring[7]}    🎡    {ring[3]}\n"
        f"     {ring[6]}  {ring[5]}  {ring[4]}\n"
        f"<i>{step_label}</i>"
    )

def _pick_roulette_outcome(user_id: int, chosen_color: str) -> str:
    if has_100_win(user_id):
        return chosen_color
    luck = db_get_user_luck(user_id)
    choices = list(ROULETTE_WEIGHTS.keys())
    weights = [float(ROULETTE_WEIGHTS[c]) for c in choices]
    if luck < 1.0:
        idx = choices.index(chosen_color)
        orig_w = weights[idx]
        new_w = orig_w * luck
        diff = orig_w - new_w
        weights[idx] = new_w
        other_indices = [i for i in range(len(choices)) if i != idx]
        other_sum = sum(weights[i] for i in other_indices)
        for i in other_indices:
            weights[i] += diff * (weights[i] / other_sum) if other_sum > 0 else diff / len(other_indices)
    return random.choices(choices, weights=weights, k=1)[0]

@router.callback_query(F.data == "roulette_start")
async def roulette_start(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(RouletteState.amount)
    await safe_edit(
        cq,
        f"🎡 <b>Рулетка</b>\n\nВведите сумму ставки — мин. {MIN_BET}₽:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_single")]]),
    )
    await cq.answer()

@router.message(RouletteState.amount)
async def roulette_amount(msg: Message, state: FSMContext):
    if not msg.text or msg.text.startswith("/"):
        await msg.answer("Введите сумму или /cancel.")
        return
    try:
        amount = float(msg.text.replace(",", ".").strip())
    except ValueError:
        await msg.answer("Введите число.")
        return
    if amount < MIN_BET:
        await msg.answer(f"Минимум {MIN_BET}₽.")
        return
    u = db_get_user(msg.from_user.id)
    if u["balance"] < amount:
        await msg.answer(f"❌ Недостаточно средств. Баланс: {u['balance']:.2f}₽")
        return
    await state.update_data(rou_amount=amount)
    await state.set_state(RouletteState.color)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🔴 Красный x1.5", callback_data="rou_color_red")],
            [InlineKeyboardButton(text="⚫ Чёрный x1.5", callback_data="rou_color_black")],
            [InlineKeyboardButton(text="🟢 Зелёный x2", callback_data="rou_color_green")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_single")],
        ]
    )
    await msg.answer(f"🎡 Ставка: <b>{amount:.2f}₽</b>\n\nВыберите цвет:", reply_markup=kb)

@router.callback_query(RouletteState.color, F.data.startswith("rou_color_"))
async def roulette_color(cq: CallbackQuery, state: FSMContext):
    color = cq.data[len("rou_color_") :]
    data = await state.get_data()
    amount = data.get("rou_amount")
    if not amount:
        await cq.answer("Сессия истекла", show_alert=True)
        return
    await state.update_data(rou_color=color)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🎯 Крутить", callback_data="rou_spin")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_single")],
        ]
    )
    await safe_edit(
        cq,
        f"🎡 Ставка: <b>{amount:.2f}₽</b>\nЦвет: {COLOR_EMOJI[color]} {COLOR_NAME[color]} — x{ROULETTE_MULTS[color]}",
        reply_markup=kb,
    )
    await cq.answer()

@router.callback_query(F.data == "rou_spin")
async def roulette_spin(cq: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    amount = data.get("rou_amount")
    color = data.get("rou_color")
    if not amount or not color:
        await cq.answer("Сессия истекла", show_alert=True)
        return
    u = db_get_user(cq.from_user.id)
    if u["balance"] < amount:
        await cq.answer("Недостаточно средств", show_alert=True)
        return
    db_change_balance(cq.from_user.id, -amount)
    await state.clear()

    outcome = _pick_roulette_outcome(cq.from_user.id, color)
    mult = ROULETTE_MULTS[outcome]
    wheel_ring = ["🔴", "⚫", "🔴", "⚫", "🟢", "🔴", "⚫", "🟢"]

    for step in range(6):
        shifted = [wheel_ring[(i + step) % len(wheel_ring)] for i in range(8)]
        try:
            await cq.message.edit_text(
                f"🎡 <b>РУЛЕТКА</b>\n\nВаш выбор: {COLOR_EMOJI[color]} {COLOR_NAME[color]}\n\n"
                + _render_roulette_circle(shifted, "Колесо вращается по кругу...")
            )
        except Exception:
            pass
        await asyncio.sleep(0.22 + step * 0.04)

    final_ring = [COLOR_EMOJI[outcome], "⚫", "🔴", "⚫", "🟢", "🔴", "⚫", "🔴"]
    if outcome == color:
        payout = round(amount * mult, 2)
        db_change_balance(cq.from_user.id, payout)
        db_log_game(cq.from_user.id, "roulette", amount, payout, f"pick={color}, out={outcome}")
        new_bal = db_get_user(cq.from_user.id)["balance"]
        res_txt = (
            f"🎉 <b>ПОБЕДА!</b>\n\n" + _render_roulette_circle(final_ring, f"Выпало: {COLOR_EMOJI[outcome]} {COLOR_NAME[outcome]}")
            + f"\n\n✅ Выигрыш: <b>+{payout:.2f}₽</b>\n💵 Баланс: <b>{new_bal:.2f}₽</b>"
        )
    else:
        db_log_game(cq.from_user.id, "roulette", amount, 0.0, f"pick={color}, out={outcome}")
        new_bal = db_get_user(cq.from_user.id)["balance"]
        res_txt = (
            f"😢 <b>Проигрыш</b>\n\n" + _render_roulette_circle(final_ring, f"Выпало: {COLOR_EMOJI[outcome]} {COLOR_NAME[outcome]}")
            + f"\n\n❌ Потеряно: <b>-{amount:.2f}₽</b>\n💵 Баланс: <b>{new_bal:.2f}₽</b>"
        )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🔁 Ещё раз", callback_data="roulette_start")],
            [InlineKeyboardButton(text="⬅️ В меню", callback_data="back_menu")],
        ]
    )
    try:
        await cq.message.edit_text(res_txt, reply_markup=kb)
    except Exception:
        await cq.bot.send_message(cq.from_user.id, res_txt, reply_markup=kb)
    await cq.answer()

# --- Круговой Upgrader ---
def upgrader_chance(bet, target):
    return round((bet / target) * (1 - UPGRADER_EDGE) * 100, 1)

def upgrader_actual_chance(bet, target, user_id: int) -> float:
    if has_100_win(user_id):
        return 100.0
    base_pct = (bet / target) * (1 - UPGRADER_EDGE) * 100
    return base_pct * db_get_user_luck(user_id)

def _render_upgrader_circle(active_idx: int, mark: str = "🟢") -> str:
    cells = ["⬜"] * 8
    cells[active_idx % 8] = mark
    return (
        f"        🔻\n"
        f"     {cells[0]}  {cells[1]}  {cells[2]}\n"
        f"   {cells[7]}    ⭕    {cells[3]}\n"
        f"     {cells[6]}  {cells[5]}  {cells[4]}"
    )

@router.callback_query(F.data == "upgrader_start")
async def upgrader_start(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(UpgraderState.amount)
    await safe_edit(
        cq,
        f"⭕ <b>Upgrader</b>\n\nШаг 1. Введите сумму ставки — мин. {MIN_BET}₽:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_single")]]),
    )
    await cq.answer()

@router.message(UpgraderState.amount)
async def upgrader_amount(msg: Message, state: FSMContext):
    if not msg.text or msg.text.startswith("/"):
        await msg.answer("Введите сумму или /cancel.")
        return
    try:
        amount = float(msg.text.replace(",", ".").strip())
    except ValueError:
        await msg.answer("Введите число.")
        return
    if amount < MIN_BET:
        await msg.answer(f"Минимум {MIN_BET}₽.")
        return
    u = db_get_user(msg.from_user.id)
    if u["balance"] < amount:
        await msg.answer(f"❌ Недостаточно средств. Баланс: {u['balance']:.2f}₽")
        return
    await state.update_data(upg_bet=amount)
    await state.set_state(UpgraderState.target)
    await msg.answer(f"Шаг 2. Введите желаемую сумму выигрыша от {int(amount * 1.06) + 1} до {UPGRADER_MAX_WIN}₽:")

@router.message(UpgraderState.target)
async def upgrader_target(msg: Message, state: FSMContext):
    if not msg.text or msg.text.startswith("/"):
        await msg.answer("Введите сумму или /cancel.")
        return
    try:
        target = float(msg.text.replace(",", ".").strip())
    except ValueError:
        await msg.answer("Введите число.")
        return
    data = await state.get_data()
    bet = data.get("upg_bet")
    if not bet:
        await msg.answer("Сессия истекла.")
        await state.clear()
        return
    if target <= bet or target > UPGRADER_MAX_WIN:
        await msg.answer(f"Введите число больше ставки и до {UPGRADER_MAX_WIN}₽.")
        return
    await state.update_data(upg_target=target)
    await state.set_state(None)
    chance = upgrader_chance(bet, target)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="▶️ Крутить кольцо", callback_data="upg_run")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_single")],
        ]
    )
    await msg.answer(
        f"⭕ <b>Готово к запуску</b>\n\nСтавка: <b>{bet:.2f}₽</b>\nЦель: <b>{target:.2f}₽</b>\nШанс: <b>{chance}%</b>",
        reply_markup=kb,
    )

@router.callback_query(F.data == "upg_run")
async def upg_run(cq: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    bet = data.get("upg_bet")
    target = data.get("upg_target")
    if not bet or not target:
        await cq.answer("Сессия истекла", show_alert=True)
        return
    u = db_get_user(cq.from_user.id)
    if u["balance"] < bet:
        await cq.answer("Недостаточно средств", show_alert=True)
        return
    await cq.answer("Крутим круг...")
    await state.clear()
    db_change_balance(cq.from_user.id, -bet)
    shown_chance = upgrader_chance(bet, target)
    actual_chance = upgrader_actual_chance(bet, target, cq.from_user.id)
    win = random.random() * 100 < actual_chance

    for idx in range(7):
        try:
            await cq.message.edit_text(
                f"⭕ <b>UPGRADER</b>\n\n"
                + _render_upgrader_circle(idx, "🟢")
                + f"\n\n🎯 Цель: <b>{target:.2f}₽</b> | 🎲 Шанс: <b>{shown_chance}%</b>"
            )
        except Exception:
            pass
        await asyncio.sleep(0.24 + idx * 0.03)

    if win:
        db_change_balance(cq.from_user.id, target)
        db_log_game(cq.from_user.id, "upgrader", bet, target, f"target={target:.2f}")
        new_bal = db_get_user(cq.from_user.id)["balance"]
        res_txt = (
            f"🎉 <b>АПГРЕЙД УСПЕШЕН!</b>\n\n"
            + _render_upgrader_circle(0, "🟢")
            + f"\n\n💰 Выигрыш: <b>+{target:.2f}₽</b>\n💵 Баланс: <b>{new_bal:.2f}₽</b>"
        )
    else:
        db_log_game(cq.from_user.id, "upgrader", bet, 0.0, f"target={target:.2f}")
        new_bal = db_get_user(cq.from_user.id)["balance"]
        res_txt = (
            f"💥 <b>Апгрейд сорвался</b>\n\n"
            + _render_upgrader_circle(0, "🟥")
            + f"\n\n❌ Потеряно: <b>-{bet:.2f}₽</b>\n💵 Баланс: <b>{new_bal:.2f}₽</b>"
        )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🔁 Ещё раз", callback_data="upgrader_start")],
            [InlineKeyboardButton(text="⬅️ В меню", callback_data="back_menu")],
        ]
    )
    try:
        await cq.message.edit_text(res_txt, reply_markup=kb)
    except Exception:
        await cq.bot.send_message(cq.from_user.id, res_txt, reply_markup=kb)

# --- Ракетка ---
def generate_crash_point(user_id: int = None):
    if user_id is not None and has_100_win(user_id):
        return ROCKET_MAX
    r = random.random()
    base = random.uniform(1.1, 1.5) if r < 0.45 else (random.uniform(1.5, 2.0) if r < 0.75 else (random.uniform(2.0, 2.5) if r < 0.90 else random.uniform(2.5, 3.0)))
    if user_id is not None:
        luck = db_get_user_luck(user_id)
        if luck < 1.0:
            base = 1.0 + (base - 1.0) * luck
    return round(max(1.1, min(ROCKET_MAX, base)), 1)

def rocket_bar(mult, exploded=False, stopped=False):
    total = 12
    progress = max(0, min(total, int((mult - 1.0) / (ROCKET_MAX - 1.0) * total)))
    head = "💥" if exploded else ("🛟" if stopped else ("🚀🔥" if mult >= 2.0 else "🚀💨"))
    fill_char = "🟥" if exploded else ("🟦" if stopped else "🟩")
    return f"{fill_char * max(0, progress - 1)}{head}{'⬛' * (total - progress)}"

@router.callback_query(F.data == "rocket_start")
async def rocket_start(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(RocketState.amount)
    await safe_edit(
        cq,
        f"🚀 <b>Ракетка</b>\n\nВведите сумму ставки — мин. {MIN_BET}₽:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_single")]]),
    )
    await cq.answer()

@router.message(RocketState.amount)
async def rocket_amount(msg: Message, state: FSMContext):
    if not msg.text or msg.text.startswith("/"):
        await msg.answer("Введите сумму или /cancel.")
        return
    try:
        amount = float(msg.text.replace(",", ".").strip())
    except ValueError:
        await msg.answer("Введите число.")
        return
    if amount < MIN_BET:
        await msg.answer(f"Минимум {MIN_BET}₽.")
        return
    u = db_get_user(msg.from_user.id)
    if u["balance"] < amount:
        await msg.answer(f"❌ Недостаточно средств. Баланс: {u['balance']:.2f}₽")
        return
    await state.update_data(rocket_bet=amount)
    await state.set_state(None)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🚀 В полёт!", callback_data="rocket_fly")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_single")],
        ]
    )
    await msg.answer(f"🚀 Ставка: <b>{amount:.2f}₽</b>\n\nНажмите «В полёт»:", reply_markup=kb)

@router.callback_query(F.data == "rocket_fly")
async def rocket_fly(cq: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    amount = data.get("rocket_bet")
    if not amount:
        await cq.answer("Сессия истекла", show_alert=True)
        return
    u = db_get_user(cq.from_user.id)
    if u["balance"] < amount:
        await cq.answer("Недостаточно средств", show_alert=True)
        return
    await cq.answer("Полёт начался!")
    db_change_balance(cq.from_user.id, -amount)
    game = {"amount": amount, "mult": 1.0, "crash_point": generate_crash_point(cq.from_user.id), "stopped": False, "finished": False}
    rocket_games[cq.from_user.id] = game
    try:
        message = await cq.message.edit_text(f"🚀 <b>Взлёт!</b>\n\n{rocket_bar(1.0)}\n\n📈 <b>1.0×</b>", reply_markup=stop_kb())
    except Exception:
        message = await cq.bot.send_message(cq.from_user.id, f"🚀 <b>Взлёт!</b>\n\n{rocket_bar(1.0)}\n\n📈 <b>1.0×</b>", reply_markup=stop_kb())
    await run_rocket_animation(cq.from_user.id, message, game)

@router.callback_query(F.data == "rocket_stop")
async def rocket_stop(cq: CallbackQuery):
    game = rocket_games.get(cq.from_user.id)
    if not game or game.get("finished"):
        await cq.answer("Игра не активна", show_alert=True)
        return
    game["stopped"] = True
    await cq.answer(f"🛑 Стоп на {game['mult']:.1f}x!")

async def run_rocket_animation(user_id, message, game):
    try:
        while game["mult"] < ROCKET_MAX - 0.001:
            await asyncio.sleep(ROCKET_TICK)
            if game["finished"]:
                return
            if game["stopped"]:
                game["finished"] = True
                payout = round(game["amount"] * game["mult"], 2)
                db_change_balance(user_id, payout)
                db_log_game(user_id, "rocket", game["amount"], payout, f"stop={game['mult']:.1f}x")
                new_bal = db_get_user(user_id)["balance"]
                try:
                    await message.edit_text(f"✅ <b>СТОП {game['mult']:.1f}×!</b>\n\n💰 +{payout:.2f}₽\n💵 Баланс: <b>{new_bal:.2f}₽</b>", reply_markup=rocket_end_kb())
                except Exception:
                    pass
                return
            game["mult"] = round(game["mult"] + ROCKET_STEP, 1)
            if game["mult"] >= game["crash_point"]:
                game["finished"] = True
                db_log_game(user_id, "rocket", game["amount"], 0.0, f"crash={game['mult']:.1f}x")
                new_bal = db_get_user(user_id)["balance"]
                try:
                    await message.edit_text(f"💥 <b>ВЗРЫВ на {game['mult']:.1f}×!</b>\n\n❌ -{game['amount']:.2f}₽\n💵 Баланс: <b>{new_bal:.2f}₽</b>", reply_markup=rocket_end_kb())
                except Exception:
                    pass
                return
            try:
                await message.edit_text(
                    f"🚀 <b>Полёт...</b>\n\n{rocket_bar(game['mult'])}\n\n📈 <b>{game['mult']:.1f}×</b> | 💰 <b>{game['amount'] * game['mult']:.2f}₽</b>",
                    reply_markup=stop_kb(),
                )
            except Exception:
                pass
    finally:
        rocket_games.pop(user_id, None)

# --- Кубик с анимацией ---
@router.callback_query(F.data == "dice_single_start")
async def dice_single_start(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(DiceSingleState.amount)
    await safe_edit(cq, f"🎲 <b>Кубик</b>\n\nВведите сумму ставки — мин. {MIN_BET}₽:", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_single")]]))
    await cq.answer()

@router.message(DiceSingleState.amount)
async def dice_single_amount(msg: Message, state: FSMContext):
    try:
        amount = float((msg.text or "").replace(",", ".").strip())
    except ValueError:
        await msg.answer("Введите число.")
        return
    if amount < MIN_BET or db_get_user(msg.from_user.id)["balance"] < amount:
        await msg.answer("❌ Неверная сумма или недостаточно средств.")
        return
    await state.update_data(dice_bet=amount)
    await state.set_state(DiceSingleState.pick)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=f"📉 Меньше 1–3 ×{DICE_SINGLE_MULT}", callback_data="dice_pick_low")],
            [InlineKeyboardButton(text=f"📈 Больше 4–6 ×{DICE_SINGLE_MULT}", callback_data="dice_pick_high")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_single")],
        ]
    )
    await msg.answer(f"🎲 Ставка: <b>{amount:.2f}₽</b>. Выберите диапазон:", reply_markup=kb)

@router.callback_query(DiceSingleState.pick, F.data.startswith("dice_pick_"))
async def dice_single_roll(cq: CallbackQuery, state: FSMContext):
    pick = cq.data[len("dice_pick_") :]
    amount = (await state.get_data()).get("dice_bet")
    db_change_balance(cq.from_user.id, -amount)
    await state.clear()
    await cq.answer("Бросаем кубик...")

    dice_faces = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣"]
    for step in range(4):
        try:
            await cq.message.edit_text(
                f"🎲 <b>Кубик катится по столу...</b>\n\n"
                f"   🎲 ➔ {dice_faces[random.randint(0, 5)]} ➔ 🎲\n"
                f"<i>Бросок #{step + 1}...</i>"
            )
        except Exception:
            pass
        await asyncio.sleep(0.26)

    is_win = True if has_100_win(cq.from_user.id) else (random.random() < 0.5 * db_get_user_luck(cq.from_user.id))
    rolled = (random.randint(1, 3) if pick == "low" else random.randint(4, 6)) if is_win else (random.randint(4, 6) if pick == "low" else random.randint(1, 3))
    payout = round(amount * DICE_SINGLE_MULT, 2) if is_win else 0.0
    if payout:
        db_change_balance(cq.from_user.id, payout)
    db_log_game(cq.from_user.id, "dice_single", amount, payout, f"pick={pick}, roll={rolled}")
    bal = db_get_user(cq.from_user.id)["balance"]
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔁 Ещё раз", callback_data="dice_single_start")], [InlineKeyboardButton(text="⬅️ В меню", callback_data="back_menu")]])
    await safe_edit(cq, f"🎲 Выпало: <b>{rolled}</b> {dice_faces[rolled - 1]}\n" + (f"✅ Выигрыш: <b>+{payout:.2f}₽</b>" if payout else f"❌ Проигрыш: <b>-{amount:.2f}₽</b>") + f"\n💵 Баланс: <b>{bal:.2f}₽</b>", reply_markup=kb)

# --- Сапёр с анимацией ---
@router.callback_query(F.data == "mines_single_start")
async def mines_single_start(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(MinesSingleState.amount)
    await safe_edit(cq, f"💣 <b>Сапёр</b>\n\nВведите сумму ставки — мин. {MIN_BET}₽:", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_single")]]))
    await cq.answer()

@router.message(MinesSingleState.amount)
async def mines_single_amount(msg: Message, state: FSMContext):
    try:
        amount = float((msg.text or "").replace(",", ".").strip())
    except ValueError:
        await msg.answer("Введите число.")
        return
    if amount < MIN_BET or db_get_user(msg.from_user.id)["balance"] < amount:
        await msg.answer("❌ Неверная сумма или недостаточно средств.")
        return
    await state.update_data(mines_bet=amount)
    await state.set_state(MinesSingleState.cell)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=str(i), callback_data=f"mine_cell_{i}") for i in range(1, 4)],
            [InlineKeyboardButton(text=str(i), callback_data=f"mine_cell_{i}") for i in range(4, 6)],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_single")],
        ]
    )
    await msg.answer(f"💣 Ставка: <b>{amount:.2f}₽</b> ×{MINES_SINGLE_MULT}. Выберите ячейку 1–5:", reply_markup=kb)

@router.callback_query(MinesSingleState.cell, F.data.startswith("mine_cell_"))
async def mines_single_open(cq: CallbackQuery, state: FSMContext):
    cell = int(cq.data[len("mine_cell_") :])
    amount = (await state.get_data()).get("mines_bet")
    db_change_balance(cq.from_user.id, -amount)
    await state.clear()
    await cq.answer("Проверяем ячейку...")

    for frame in ["🔎 Сканируем сектор...", "⚡ Обезвреживаем детонатор...", "🔓 Вскрываем капсулу..."]:
        board = ["🟦"] * 5
        board[cell - 1] = "🟡"
        try:
            await cq.message.edit_text(f"💣 <b>Сапёр</b>\n\n{'  '.join(board)}\n\n<i>{frame}</i>")
        except Exception:
            pass
        await asyncio.sleep(0.28)

    is_safe = True if has_100_win(cq.from_user.id) else (random.random() < 0.8 * db_get_user_luck(cq.from_user.id))
    payout = round(amount * MINES_SINGLE_MULT, 2) if is_safe else 0.0
    if payout:
        db_change_balance(cq.from_user.id, payout)
    db_log_game(cq.from_user.id, "mines_single", amount, payout, f"cell={cell}, safe={is_safe}")
    bal = db_get_user(cq.from_user.id)["balance"]
    final_board = ["💎"] * 5
    if not is_safe:
        final_board[cell - 1] = "💥"
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔁 Ещё раз", callback_data="mines_single_start")], [InlineKeyboardButton(text="⬅️ В меню", callback_data="back_menu")]])
    await safe_edit(
        cq,
        f"💣 <b>Сапёр</b>\n\n{'  '.join(final_board)}\n\n"
        + (f"💎 Безопасно #{cell}! Выигрыш: <b>+{payout:.2f}₽</b>" if is_safe else f"💥 Мина в #{cell}! Потеряно: <b>-{amount:.2f}₽</b>")
        + f"\n💵 Баланс: <b>{bal:.2f}₽</b>",
        reply_markup=kb,
    )

# --- Колесо фортуны с круговой анимацией ---
@router.callback_query(F.data == "wheel_start")
async def wheel_start(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(WheelState.amount)
    await safe_edit(cq, f"🎯 <b>Колесо фортуны</b>\n\nВведите сумму ставки — мин. {MIN_BET}₽:", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_single")]]))
    await cq.answer()

@router.message(WheelState.amount)
async def wheel_spin(msg: Message, state: FSMContext):
    try:
        amount = float((msg.text or "").replace(",", ".").strip())
    except ValueError:
        await msg.answer("Введите число.")
        return
    if amount < MIN_BET or db_get_user(msg.from_user.id)["balance"] < amount:
        await msg.answer("❌ Неверная сумма или недостаточно средств.")
        return
    await state.clear()
    db_change_balance(msg.from_user.id, -amount)

    status_msg = await msg.answer("🎯 <b>Запускаем Колесо фортуны...</b>")
    sectors = [f"×{m}" for m in WHEEL_SINGLE_MULTS]
    for step in range(6):
        s = [sectors[(i + step) % len(sectors)] for i in range(8)]
        ring_txt = (
            f"          🔻\n"
            f"    {s[0]}   {s[1]}   {s[2]}\n"
            f"  {s[7]}      🎡      {s[3]}\n"
            f"    {s[6]}   {s[5]}   {s[4]}"
        )
        try:
            await status_msg.edit_text(f"🎯 <b>КОЛЕСО ФОРТУНЫ</b>\n\n{ring_txt}\n\n<i>Вращается...</i>")
        except Exception:
            pass
        await asyncio.sleep(0.24 + step * 0.04)

    mult = 3.0 if has_100_win(msg.from_user.id) else random.choice(WHEEL_SINGLE_MULTS)
    payout = round(amount * mult, 2)
    if payout > 0:
        db_change_balance(msg.from_user.id, payout)
    db_log_game(msg.from_user.id, "wheel", amount, payout, f"x{mult}")
    bal = db_get_user(msg.from_user.id)["balance"]
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔁 Ещё раз", callback_data="wheel_start")], [InlineKeyboardButton(text="⬅️ В меню", callback_data="back_menu")]])
    try:
        await status_msg.edit_text(f"🎯 Колесо остановилось на <b>×{mult}</b>!\nВыплата: <b>{payout:.2f}₽</b>\n💵 Баланс: <b>{bal:.2f}₽</b>", reply_markup=kb)
    except Exception:
        await msg.answer(f"🎯 Колесо остановилось на <b>×{mult}</b>!\nВыплата: <b>{payout:.2f}₽</b>\n💵 Баланс: <b>{bal:.2f}₽</b>", reply_markup=kb)

# --- Полноценный Блэкджек 21 (одиночный) ---
CARD_RANKS = ["2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K", "A"]
CARD_SUITS = ["♠️", "♥️", "♦️", "♣️"]

def _build_deck() -> list[tuple[str, str]]:
    deck = [(r, s) for r in CARD_RANKS for s in CARD_SUITS]
    random.shuffle(deck)
    return deck

def _hand_score(cards: list[tuple[str, str]]) -> int:
    total = 0
    aces = 0
    for r, _ in cards:
        if r in ("J", "Q", "K"):
            total += 10
        elif r == "A":
            total += 11
            aces += 1
        else:
            total += int(r)
    while total > 21 and aces > 0:
        total -= 10
        aces -= 1
    return total

def _fmt_cards(cards: list[tuple[str, str]], hide_second: bool = False) -> str:
    if hide_second and len(cards) >= 2:
        return f"[{cards[0][0]}{cards[0][1]}] [🂠]"
    return " ".join(f"[{r}{s}]" for r, s in cards)

def _bj_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🃏 Взять карту", callback_data="bj_hit"),
                InlineKeyboardButton(text="🛑 Хватит", callback_data="bj_stand"),
            ]
        ]
    )

@router.callback_query(F.data == "bj_start")
async def bj_start(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(BlackjackState.amount)
    await safe_edit(
        cq,
        f"🃏 <b>Блэкджек 21</b>\n\nВведите сумму ставки — мин. {MIN_BET}₽:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_single")]]),
    )
    await cq.answer()

@router.message(BlackjackState.amount)
async def bj_deal(msg: Message, state: FSMContext):
    try:
        amount = float((msg.text or "").replace(",", ".").strip())
    except ValueError:
        await msg.answer("Введите число.")
        return
    if amount < MIN_BET or db_get_user(msg.from_user.id)["balance"] < amount:
        await msg.answer("❌ Неверная сумма или недостаточно средств.")
        return
    await state.clear()
    db_change_balance(msg.from_user.id, -amount)

    deck = _build_deck()
    if has_100_win(msg.from_user.id):
        player = [("A", "♠️"), ("K", "♥️")]
        dealer = [("9", "♣️"), ("8", "♦️")]
    else:
        player = [deck.pop(), deck.pop()]
        dealer = [deck.pop(), deck.pop()]

    p_score = _hand_score(player)
    d_score = _hand_score(dealer)

    # Проверка натурального 21 сразу при раздаче
    if p_score == 21:
        if d_score == 21:
            payout = amount
            outcome = "🤝 У обоих Блэкджек 21! Возврат ставки."
        else:
            payout = round(amount * BLACKJACK_BJ_MULT, 2)
            outcome = f"🔥 <b>НАТУРАЛЬНЫЙ БЛЭКДЖЕК 21!</b> Выигрыш <b>+{payout:.2f}₽</b>"
        db_change_balance(msg.from_user.id, payout)
        db_log_game(msg.from_user.id, "blackjack", amount, payout, f"natural21 p={p_score} d={d_score}")
        bal = db_get_user(msg.from_user.id)["balance"]
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔁 Ещё раз", callback_data="bj_start")], [InlineKeyboardButton(text="⬅️ В меню", callback_data="back_menu")]])
        await msg.answer(
            f"🃏 <b>Блэкджек 21</b>\n\n"
            f"Ваши карты: {_fmt_cards(player)} — <b>{p_score}</b>\n"
            f"Карты дилера: {_fmt_cards(dealer)} — <b>{d_score}</b>\n\n"
            f"{outcome}\n💵 Баланс: <b>{bal:.2f}₽</b>",
            reply_markup=kb,
        )
        return

    bj_single_games[msg.from_user.id] = {
        "bet": amount,
        "deck": deck,
        "player": player,
        "dealer": dealer,
    }
    await msg.answer(
        f"🃏 <b>Блэкджек 21</b>\n\n"
        f"Ставка: <b>{amount:.2f}₽</b>\n"
        f"Ваши карты: {_fmt_cards(player)} — <b>{p_score} очков</b>\n"
        f"Карты дилера: {_fmt_cards(dealer, hide_second=True)}\n\n"
        f"Выберите действие:",
        reply_markup=_bj_kb(),
    )

@router.callback_query(F.data == "bj_hit")
async def bj_hit(cq: CallbackQuery):
    uid = cq.from_user.id
    game = bj_single_games.get(uid)
    if not game:
        await cq.answer("Партия не активна", show_alert=True)
        return
    await cq.answer("Берём карту...")
    if has_100_win(uid):
        need = max(1, 21 - _hand_score(game["player"]))
        rank = "A" if need == 1 or need == 11 else (str(need) if 2 <= need <= 10 else "K")
        game["player"].append((rank, random.choice(CARD_SUITS)))
    else:
        game["player"].append(game["deck"].pop())

    p_score = _hand_score(game["player"])
    if p_score > 21:
        bj_single_games.pop(uid, None)
        db_log_game(uid, "blackjack", game["bet"], 0.0, f"bust p={p_score}")
        bal = db_get_user(uid)["balance"]
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔁 Ещё раз", callback_data="bj_start")], [InlineKeyboardButton(text="⬅️ В меню", callback_data="back_menu")]])
        await safe_edit(
            cq,
            f"💥 <b>ПЕРЕБОР!</b>\n\n"
            f"Ваши карты: {_fmt_cards(game['player'])} — <b>{p_score} очков</b>\n"
            f"Карты дилера: {_fmt_cards(game['dealer'])} — <b>{_hand_score(game['dealer'])}</b>\n\n"
            f"❌ Потеряно: <b>-{game['bet']:.2f}₽</b>\n💵 Баланс: <b>{bal:.2f}₽</b>",
            reply_markup=kb,
        )
        return

    if p_score == 21:
        await _bj_finish_dealer(cq, uid, game)
        return

    await safe_edit(
        cq,
        f"🃏 <b>Блэкджек 21</b>\n\n"
        f"Ставка: <b>{game['bet']:.2f}₽</b>\n"
        f"Ваши карты: {_fmt_cards(game['player'])} — <b>{p_score} очков</b>\n"
        f"Карты дилера: {_fmt_cards(game['dealer'], hide_second=True)}\n\n"
        f"Ещё карту или хватит?",
        reply_markup=_bj_kb(),
    )

@router.callback_query(F.data == "bj_stand")
async def bj_stand(cq: CallbackQuery):
    uid = cq.from_user.id
    game = bj_single_games.get(uid)
    if not game:
        await cq.answer("Партия не активна", show_alert=True)
        return
    await cq.answer("Ход дилера...")
    await _bj_finish_dealer(cq, uid, game)

async def _bj_finish_dealer(cq: CallbackQuery, uid: int, game: dict):
    bj_single_games.pop(uid, None)
    p_score = _hand_score(game["player"])
    while _hand_score(game["dealer"]) < 17:
        try:
            await cq.message.edit_text(
                f"🃏 <b>Дилер добирает карты...</b>\n\n"
                f"Ваши карты: {_fmt_cards(game['player'])} — <b>{p_score}</b>\n"
                f"Карты дилера: {_fmt_cards(game['dealer'])} — <b>{_hand_score(game['dealer'])}</b>"
            )
        except Exception:
            pass
        await asyncio.sleep(0.35)
        if has_100_win(uid):
            # Гарантируем перебор или меньший счёт у дилера
            game["dealer"].append(("10", "♠️"))
            if _hand_score(game["dealer"]) <= 21 and _hand_score(game["dealer"]) >= p_score:
                game["dealer"].append(("10", "♣️"))
            break
        game["dealer"].append(game["deck"].pop())

    d_score = _hand_score(game["dealer"])
    bet = game["bet"]
    if d_score > 21 or p_score > d_score:
        payout = round(bet * BLACKJACK_WIN_MULT, 2)
        db_change_balance(uid, payout)
        res_line = f"🎉 <b>ПОБЕДА!</b> Выигрыш: <b>+{payout:.2f}₽</b>"
    elif p_score == d_score:
        payout = bet
        db_change_balance(uid, payout)
        res_line = f"🤝 <b>НИЧЬЯ!</b> Возврат ставки: <b>{payout:.2f}₽</b>"
    else:
        payout = 0.0
        res_line = f"😢 <b>Дилер выиграл.</b> Потеряно: <b>-{bet:.2f}₽</b>"

    db_log_game(uid, "blackjack", bet, payout, f"p={p_score}, d={d_score}")
    bal = db_get_user(uid)["balance"]
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔁 Ещё раз", callback_data="bj_start")], [InlineKeyboardButton(text="⬅️ В меню", callback_data="back_menu")]])
    await safe_edit(
        cq,
        f"🃏 <b>Блэкджек 21 — Итог</b>\n\n"
        f"Ваши карты: {_fmt_cards(game['player'])} — <b>{p_score} очков</b>\n"
        f"Карты дилера: {_fmt_cards(game['dealer'])} — <b>{d_score} очков</b>\n\n"
        f"{res_line}\n💵 Баланс: <b>{bal:.2f}₽</b>",
        reply_markup=kb,
    )

# =====================================================================
# 8. ИГРЫ 1 НА 1 (8 ИГР С АНИМАЦИЯМИ И ПОЛНЫМ БЛЭКДЖЕКОМ 1 НА 1)
# =====================================================================
@router.callback_query(F.data == "menu_pvp")
async def menu_pvp(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_edit(cq, f"⚔️ <b>Игра 1 на 1 — {SHOP_NAME}</b>\n\nВыберите игру:", reply_markup=pvp_menu_kb())
    await cq.answer()

@router.callback_query(F.data.startswith("pvp_info_"))
async def pvp_info(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    game_type = cq.data[len("pvp_info_") :]
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="▶️ Играть", callback_data=f"pvp_play_{game_type}")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_pvp")],
        ]
    )
    await safe_edit(cq, INSTRUCTIONS[game_type], reply_markup=kb)
    await cq.answer()

@router.callback_query(F.data.startswith("pvp_play_"))
async def pvp_play(cq: CallbackQuery, state: FSMContext):
    if is_user_in_game(cq.from_user.id):
        await cq.answer("Вы уже находитесь в игре", show_alert=True)
        return
    game_type = cq.data[len("pvp_play_") :]
    await state.clear()
    await state.update_data(pvp_game_type=game_type)
    await state.set_state(PvPInvite.opponent)
    await safe_edit(cq, "Введите @username друга для приглашения:", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_pvp")]]))
    await cq.answer()

@router.message(PvPInvite.opponent)
async def pvp_opponent(msg: Message, state: FSMContext):
    if not msg.text or not msg.text.startswith("@"):
        await msg.answer("Введите @username.")
        return
    opp = db_get_user_by_username(msg.text.strip()[1:])
    if not opp or opp["user_id"] == msg.from_user.id or opp["banned"]:
        await msg.answer("Пользователь недоступен.")
        return
    await state.update_data(pvp_p1_id=msg.from_user.id, pvp_p2_id=opp["user_id"])
    await state.set_state(PvPBet.amount)
    await msg.answer(f"💰 Введите сумму ставки — мин. {MIN_PVP_BET}₽:")

@router.message(PvPBet.amount)
async def pvp_bet_amount(msg: Message, state: FSMContext):
    try:
        amount = float((msg.text or "").replace(",", ".").strip())
    except ValueError:
        await msg.answer("Введите число.")
        return
    if amount < MIN_PVP_BET:
        await msg.answer(f"Минимум {MIN_PVP_BET}₽.")
        return
    data = await state.get_data()
    p1_id, p2_id, game_type = data["pvp_p1_id"], data["pvp_p2_id"], data.get("pvp_game_type", "rps")
    if db_get_user(p1_id)["balance"] < amount:
        await msg.answer("❌ Недостаточно средств.")
        return
    iid = uuid.uuid4().hex[:8]
    invites[iid] = {"game": game_type, "p1": p1_id, "p2": p2_id, "bet": amount, "proposer": p1_id}
    await state.clear()
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=f"✅ Согласиться {amount:.2f}₽", callback_data=f"pvp_ok_{iid}")],
            [InlineKeyboardButton(text="❌ Отказаться", callback_data=f"pvp_no_{iid}")],
        ]
    )
    pname = msg.from_user.username or f"id{msg.from_user.id}"
    await msg.bot.send_message(p2_id, f"⚔️ Приглашение от @{pname} на <b>{amount:.2f}₽</b>:", reply_markup=kb)
    await show_main_menu(msg.bot, msg.from_user.id, text="✅ Приглашение отправлено!")

@router.callback_query(F.data.startswith("pvp_no_"))
async def pvp_decline(cq: CallbackQuery):
    iid = cq.data[len("pvp_no_") :]
    inv = invites.pop(iid, None)
    if inv:
        try:
            await cq.bot.send_message(inv["p1"], "❌ Соперник отказался от игры.")
        except Exception:
            pass
    await cq.message.edit_text("Вы отказались от игры.")
    await cq.answer()

async def _resolve_pvp_duel_animated(
    bot, gid: str, p1: int, p2: int, bet: float, score1: float, score2: float, game_name: str, frames: list[str], summary: str
):
    cleanup_game_by_id(gid)
    msgs = {}
    for uid in (p1, p2):
        try:
            msgs[uid] = await bot.send_message(uid, frames[0])
        except Exception:
            msgs[uid] = None
    for frame in frames[1:]:
        await asyncio.sleep(0.32)
        for uid, m in msgs.items():
            if m:
                try:
                    await m.edit_text(frame)
                except Exception:
                    pass
    await asyncio.sleep(0.3)

    if has_100_win(p1) and not has_100_win(p2):
        winner, loser = p1, p2
    elif has_100_win(p2) and not has_100_win(p1):
        winner, loser = p2, p1
    else:
        winner, loser = (p1, p2) if score1 >= score2 else (p2, p1)

    payout = round(bet * 2, 2)
    db_change_balance(winner, payout)
    db_log_game(winner, game_name, bet, payout, f"vs={loser} {summary}")
    db_log_game(loser, game_name, bet, 0.0, f"vs={winner} {summary}")
    for uid in (p1, p2):
        bal = db_get_user(uid)["balance"]
        if uid == winner:
            await bot.send_message(uid, f"🏆 <b>ПОБЕДА!</b>\n{summary}\nВыигрыш: <b>+{payout:.2f}₽</b>\n💵 Баланс: <b>{bal:.2f}₽</b>")
        else:
            await bot.send_message(uid, f"😢 Поражение.\n{summary}\nПотеряно: <b>-{bet:.2f}₽</b>\n💵 Баланс: <b>{bal:.2f}₽</b>")

@router.callback_query(F.data.startswith("pvp_ok_"))
async def pvp_accept(cq: CallbackQuery):
    iid = cq.data[len("pvp_ok_") :]
    inv = invites.get(iid)
    if not inv or cq.from_user.id not in (inv["p1"], inv["p2"]) or cq.from_user.id == inv["proposer"]:
        await cq.answer("Недоступно", show_alert=True)
        return
    p1, p2, bet = inv["p1"], inv["p2"], inv["bet"]
    if db_get_user(p1)["balance"] < bet or db_get_user(p2)["balance"] < bet:
        await cq.answer("Недостаточно средств", show_alert=True)
        return
    invites.pop(iid, None)
    db_change_balance(p1, -bet)
    db_change_balance(p2, -bet)
    gid = uuid.uuid4().hex[:8]
    await cq.answer("Старт!")

    if inv["game"] == "pvp_bj":
        await _start_pvp_blackjack(cq.bot, gid, p1, p2, bet)
    elif inv["game"] == "pvp_darts":
        s1, s2 = random.randint(1, 10), random.randint(1, 10)
        if has_100_win(p1):
            s1, s2 = 10, random.randint(1, 7)
        elif has_100_win(p2):
            s2, s1 = 10, random.randint(1, 7)
        frames = [
            "🎯 <b>Дартс 1 на 1</b>\n\n🏹 Прицеливаемся в мишень...",
            "🎯 <b>Дартс 1 на 1</b>\n\n💨 Дротики летят в цель...",
            "🎯 <b>Дартс 1 на 1</b>\n\n📍 Подсчитываем очки...",
        ]
        await _resolve_pvp_duel_animated(cq.bot, gid, p1, p2, bet, s1, s2, "pvp_darts", frames, f"Дартс: {s1} vs {s2}")
    elif inv["game"] == "pvp_twodice":
        s1, s2 = random.randint(2, 12), random.randint(2, 12)
        if has_100_win(p1):
            s1, s2 = 12, random.randint(2, 9)
        elif has_100_win(p2):
            s2, s1 = 12, random.randint(2, 9)
        frames = [
            "🎲🎲 <b>Сумма костей 1 на 1</b>\n\n🔄 Встряхиваем стакан с костями...",
            "🎲🎲 <b>Сумма костей 1 на 1</b>\n\n🎲 Кости катятся по столу...",
            "🎲🎲 <b>Сумма костей 1 на 1</b>\n\n✨ Фиксируем комбинацию...",
        ]
        await _resolve_pvp_duel_animated(cq.bot, gid, p1, p2, bet, s1, s2, "pvp_twodice", frames, f"Сумма костей: {s1} vs {s2}")
    elif inv["game"] == "pvp_oddeven":
        num = random.randint(1, 10)
        s1, s2 = (1 if num % 2 == 0 else 0), (0 if num % 2 == 0 else 1)
        frames = [
            "🔢 <b>Чёт / Нечет</b>\n\n🌀 Крутим барабан чисел: [ 2 | 7 | 4 ]",
            "🔢 <b>Чёт / Нечет</b>\n\n🌀 Крутим барабан чисел: [ 9 | 6 | 1 ]",
            "🔢 <b>Чёт / Нечет</b>\n\n🎯 Число замедляется...",
        ]
        await _resolve_pvp_duel_animated(cq.bot, gid, p1, p2, bet, s1, s2, "pvp_oddeven", frames, f"Выпало число: {num}")
    else:
        s1, s2 = random.randint(1, 6), random.randint(1, 6)
        if has_100_win(p1):
            s1, s2 = 6, random.randint(1, 4)
        elif has_100_win(p2):
            s2, s1 = 6, random.randint(1, 4)
        frames = [
            "⚔️ <b>Дуэль 1 на 1</b>\n\n🌀 Подготовка раунда...",
            "⚔️ <b>Дуэль 1 на 1</b>\n\n⚡ Определяем победителя...",
        ]
        await _resolve_pvp_duel_animated(cq.bot, gid, p1, p2, bet, s1, s2, inv["game"], frames, f"Счёт: {s1} vs {s2}")

# --- Полноценный Блэкджек 1 на 1 ---
async def _start_pvp_blackjack(bot, gid: str, p1: int, p2: int, bet: float):
    deck = _build_deck()
    h1 = [("A", "♠️"), ("K", "♥️")] if has_100_win(p1) else [deck.pop(), deck.pop()]
    h2 = [("A", "♦️"), ("Q", "♣️")] if has_100_win(p2) else [deck.pop(), deck.pop()]
    pvp_bj_games[gid] = {
        "p1": p1,
        "p2": p2,
        "bet": bet,
        "deck": deck,
        "hands": {p1: h1, p2: h2},
        "done": {p1: False, p2: False},
        "resolved": False,
    }
    for uid in (p1, p2):
        hand = pvp_bj_games[gid]["hands"][uid]
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(text="🃏 Ещё карту", callback_data=f"pvpbj_hit_{gid}"),
                    InlineKeyboardButton(text="🛑 Хватит", callback_data=f"pvpbj_stand_{gid}"),
                ]
            ]
        )
        await bot.send_message(
            uid,
            f"🃏 <b>Блэкджек 1 на 1</b>\n\n"
            f"Ставка: <b>{bet:.2f}₽</b>\n"
            f"Ваши карты: {_fmt_cards(hand)} — <b>{_hand_score(hand)} очков</b>\n\n"
            f"Доберите карту или остановитесь:",
            reply_markup=kb,
        )

@router.callback_query(F.data.startswith("pvpbj_hit_"))
async def pvpbj_hit(cq: CallbackQuery):
    gid = cq.data[len("pvpbj_hit_") :]
    game = pvp_bj_games.get(gid)
    uid = cq.from_user.id
    if not game or game["resolved"] or uid not in game["hands"]:
        await cq.answer("Игра не активна", show_alert=True)
        return
    if game["done"][uid]:
        await cq.answer("Вы уже остановились", show_alert=True)
        return
    await cq.answer("Карта выдана")
    game["hands"][uid].append(game["deck"].pop())
    sc = _hand_score(game["hands"][uid])
    if sc >= 21:
        game["done"][uid] = True
        await safe_edit(cq, f"🃏 Ваши карты: {_fmt_cards(game['hands'][uid])} — <b>{sc} очков</b>\n\nОжидаем соперника...")
        await _check_pvp_bj_finish(cq.bot, gid)
    else:
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(text="🃏 Ещё карту", callback_data=f"pvpbj_hit_{gid}"),
                    InlineKeyboardButton(text="🛑 Хватит", callback_data=f"pvpbj_stand_{gid}"),
                ]
            ]
        )
        await safe_edit(
            cq,
            f"🃏 Ваши карты: {_fmt_cards(game['hands'][uid])} — <b>{sc} очков</b>\n\nЕщё карту или хватит?",
            reply_markup=kb,
        )

@router.callback_query(F.data.startswith("pvpbj_stand_"))
async def pvpbj_stand(cq: CallbackQuery):
    gid = cq.data[len("pvpbj_stand_") :]
    game = pvp_bj_games.get(gid)
    uid = cq.from_user.id
    if not game or game["resolved"] or uid not in game["hands"]:
        await cq.answer("Игра не активна", show_alert=True)
        return
    game["done"][uid] = True
    await cq.answer("Вы остановились")
    sc = _hand_score(game["hands"][uid])
    await safe_edit(cq, f"🃏 Ваши карты: {_fmt_cards(game['hands'][uid])} — <b>{sc} очков</b>\n\nОжидаем соперника...")
    await _check_pvp_bj_finish(cq.bot, gid)

async def _check_pvp_bj_finish(bot, gid: str):
    game = pvp_bj_games.get(gid)
    if not game or game["resolved"]:
        return
    p1, p2 = game["p1"], game["p2"]
    if not (game["done"][p1] and game["done"][p2]):
        return
    game["resolved"] = True
    cleanup_game_by_id(gid)

    s1 = _hand_score(game["hands"][p1])
    s2 = _hand_score(game["hands"][p2])
    v1 = s1 if s1 <= 21 else -1
    v2 = s2 if s2 <= 21 else -1
    bet = game["bet"]

    if v1 == v2:
        for uid in (p1, p2):
            db_change_balance(uid, bet)
            db_log_game(uid, "pvp_bj", bet, bet, f"draw {s1}:{s2}")
            await bot.send_message(uid, f"🤝 <b>Ничья в Блэкджеке!</b>\nСчёт: {s1} vs {s2}\nСтавка <b>{bet:.2f}₽</b> возвращена.")
        return

    winner, loser = (p1, p2) if v1 > v2 else (p2, p1)
    payout = round(bet * 2, 2)
    db_change_balance(winner, payout)
    db_log_game(winner, "pvp_bj", bet, payout, f"vs={loser} {s1}:{s2}")
    db_log_game(loser, "pvp_bj", bet, 0.0, f"vs={winner} {s1}:{s2}")

    for uid in (p1, p2):
        my_cards = _fmt_cards(game["hands"][uid])
        opp_id = p2 if uid == p1 else p1
        opp_cards = _fmt_cards(game["hands"][opp_id])
        bal = db_get_user(uid)["balance"]
        if uid == winner:
            await bot.send_message(
                uid,
                f"🏆 <b>ПОБЕДА В БЛЭКДЖЕКЕ!</b>\n\n"
                f"Ваши карты: {my_cards} — <b>{_hand_score(game['hands'][uid])}</b>\n"
                f"Карты соперника: {opp_cards} — <b>{_hand_score(game['hands'][opp_id])}</b>\n\n"
                f"Выигрыш: <b>+{payout:.2f}₽</b>\n💵 Баланс: <b>{bal:.2f}₽</b>",
            )
        else:
            await bot.send_message(
                uid,
                f"😢 <b>Поражение в Блэкджеке</b>\n\n"
                f"Ваши карты: {my_cards} — <b>{_hand_score(game['hands'][uid])}</b>\n"
                f"Карты соперника: {opp_cards} — <b>{_hand_score(game['hands'][opp_id])}</b>\n\n"
                f"Потеряно: <b>-{bet:.2f}₽</b>\n💵 Баланс: <b>{bal:.2f}₽</b>",
            )

# =====================================================================
# 9. СОБЫТИЯ И МАРКЕТ
# =====================================================================
@router.callback_query(F.data == "menu_main")
async def menu_main(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    events = db_get_open_events()
    if not events:
        await safe_edit(cq, "📊 Активных событий пока нет.", reply_markup=main_menu_kb(cq.from_user.id))
        await cq.answer()
        return
    rows = [[InlineKeyboardButton(text=f"🎯 {e['name']}", callback_data=f"ev_{e['id']}")] for e in events]
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="back_menu")])
    await safe_edit(cq, f"🎯 <b>События — {SHOP_NAME}</b>\n\nВыберите событие:", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cq.answer()

@router.callback_query(F.data.startswith("ev_"))
async def event_view(cq: CallbackQuery):
    eid = int(cq.data.split("_")[1])
    ev = db_get_event(eid)
    if not ev or ev["status"] != "open":
        await cq.answer("Событие недоступно", show_alert=True)
        return
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=f"1️⃣ {ev['opt1']} x{ev['coef1']}", callback_data=f"bet_{eid}_1")],
            [InlineKeyboardButton(text=f"2️⃣ {ev['opt2']} x{ev['coef2']}", callback_data=f"bet_{eid}_2")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_main")],
        ]
    )
    await safe_edit(cq, f"🎯 <b>{ev['name']}</b>\n\n1 — {ev['opt1']}: <b>x{ev['coef1']}</b>\n2 — {ev['opt2']}: <b>x{ev['coef2']}</b>", reply_markup=kb)
    await cq.answer()

@router.callback_query(F.data.startswith("bet_"))
async def bet_choose(cq: CallbackQuery, state: FSMContext):
    _, eid_s, opt_s = cq.data.split("_")
    eid, opt = int(eid_s), int(opt_s)
    ev = db_get_event(eid)
    coef = ev["coef1"] if opt == 1 else ev["coef2"]
    optname = ev["opt1"] if opt == 1 else ev["opt2"]
    await state.update_data(bet_eid=eid, bet_opt=opt, bet_coef=coef, bet_optname=optname)
    await state.set_state(BetState.amount)
    await cq.message.answer(f"Вы выбрали «{optname}» x{coef}. Введите сумму ставки — мин. {MIN_BET}₽:")
    await cq.answer()

@router.message(BetState.amount)
async def bet_amount(msg: Message, state: FSMContext):
    try:
        amount = float((msg.text or "").replace(",", ".").strip())
    except ValueError:
        await msg.answer("Введите число.")
        return
    if amount < MIN_BET or db_get_user(msg.from_user.id)["balance"] < amount:
        await msg.answer("❌ Неверная сумма или недостаточно средств.")
        return
    data = await state.get_data()
    db_change_balance(msg.from_user.id, -amount)
    db_create_bet(msg.from_user.id, data["bet_eid"], data["bet_opt"], amount)
    await state.clear()
    await show_main_menu(msg.bot, msg.from_user.id, text=f"✅ Ставка {amount:.2f}₽ принята!")

@router.callback_query(F.data == "menu_market")
async def menu_market(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    all_shops = db_shop_list()
    rows = [[InlineKeyboardButton(text=f"🏪 {s['name']}", callback_data=f"mkt_view_{s['id']}")] for s in all_shops]
    if db_shop_by_owner(cq.from_user.id):
        rows.append([InlineKeyboardButton(text="🛒 Мой магазин", callback_data="mkt_my")])
    else:
        rows.append([InlineKeyboardButton(text="➕ Создать магазин", callback_data="mkt_create")])
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="back_menu")])
    await safe_edit(cq, f"🏪 <b>Маркет {SHOP_NAME}</b>\n\nМагазинов: <b>{len(all_shops)}</b>", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cq.answer()

@router.callback_query(F.data == "mkt_create")
async def mkt_create(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(MarketCreate.name_desc)
    await safe_edit(cq, "Введите <code>Название, Описание</code> магазина:", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ Отмена", callback_data="menu_market")]]))
    await cq.answer()

@router.message(MarketCreate.name_desc)
async def mkt_create_name_desc(msg: Message, state: FSMContext):
    if not msg.text or "," not in msg.text:
        await msg.answer("Формат: <code>Название, Описание</code>")
        return
    name, desc = [x.strip() for x in msg.text.split(",", 1)]
    await state.update_data(shop_name=name, shop_desc=desc)
    await state.set_state(MarketCreate.prices)
    await msg.answer("Введите товары с новой строки: <code>Товар - цена</code>")

@router.message(MarketCreate.prices)
async def mkt_create_prices(msg: Message, state: FSMContext):
    data = await state.get_data()
    sid = db_shop_create(msg.from_user.id, data["shop_name"], data["shop_desc"])
    for line in (msg.text or "").strip().split("\n"):
        if "-" in line:
            p, pr = line.rsplit("-", 1)
            try:
                db_shop_product_add(sid, p.strip(), float(pr.strip().replace(",", ".")))
            except ValueError:
                pass
    await state.clear()
    await show_main_menu(msg.bot, msg.from_user.id, text=f"✅ Магазин «{data['shop_name']}» создан в {SHOP_NAME}!")

@router.callback_query(F.data == "mkt_my")
async def mkt_my(cq: CallbackQuery):
    shop = db_shop_by_owner(cq.from_user.id)
    if shop:
        await mkt_view_shop(cq, shop["id"])

@router.callback_query(F.data.startswith("mkt_view_"))
async def mkt_view_cb(cq: CallbackQuery):
    await mkt_view_shop(cq, int(cq.data.split("_")[2]))

async def mkt_view_shop(cq: CallbackQuery, sid: int):
    shop = db_shop_get(sid)
    prods = db_shop_products(sid)
    txt = f"🏪 <b>{shop['name']}</b>\n<i>{shop['description']}</i>\n\n<b>Товары:</b>\n"
    rows = []
    for p in prods:
        txt += f"• {p['name']} — <b>{p['price']:.2f}₽</b>\n"
        if shop["owner_id"] != cq.from_user.id:
            rows.append([InlineKeyboardButton(text=f"Купить {p['name']} — {p['price']:.0f}₽", callback_data=f"mkt_buy_{sid}_{p['id']}")])
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_market")])
    await safe_edit(cq, txt, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cq.answer()

@router.callback_query(F.data.startswith("mkt_buy_"))
async def mkt_buy(cq: CallbackQuery):
    _, _, sid_s, pid_s = cq.data.split("_")
    prod = db_shop_product(int(pid_s))
    shop = db_shop_get(int(sid_s))
    u = db_get_user(cq.from_user.id)
    if not prod or not shop or u["balance"] < prod["price"]:
        await cq.answer("Недостаточно средств", show_alert=True)
        return
    db_change_balance(cq.from_user.id, -prod["price"])
    oid = db_order_create(shop["id"], cq.from_user.id, prod["id"], prod["name"], 1, prod["price"])
    try:
        await cq.bot.send_message(shop["owner_id"], f"📬 Новый заказ #{oid} в {SHOP_NAME}: {prod['name']} — {prod['price']:.2f}₽")
    except Exception:
        pass
    await cq.answer(f"Заказ #{oid} оформлен!", show_alert=True)

# =====================================================================
# 10. АДМИН-МЕНЮ, ПАРТНЁРЫ И АКТИВНЫЕ ВЫВОДЫ
# =====================================================================
def admin_menu_kb():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📤 Активные выводы", callback_data="adm_active_withdrawals")],
            [InlineKeyboardButton(text="🎟 Промокоды", callback_data="adm_promo")],
            [InlineKeyboardButton(text="🤝 Добавить / удалить партнёра", callback_data="adm_partners")],
            [InlineKeyboardButton(text="👥 Балансы пользователей", callback_data="staff_users")],
            [InlineKeyboardButton(text="💳 Изменить баланс игрока", callback_data="adm_bal_start")],
            [InlineKeyboardButton(text="📉 Шанс игрока", callback_data="adm_luck_start")],
            [InlineKeyboardButton(text="📉 Шансы для всех", callback_data="adm_luck_all")],
            [InlineKeyboardButton(text="🔨 Бан / Разбан игрока", callback_data="adm_ban_start")],
            [InlineKeyboardButton(text="📢 Объявление", callback_data="staff_broadcast")],
            [InlineKeyboardButton(text="✨ Премиум-рассылка", callback_data="staff_broadcast_premium")],
            [InlineKeyboardButton(text="🎫 Управление розыгрышем", callback_data="adm_raffle")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="back_menu")],
        ]
    )

@router.callback_query(F.data == "menu_admin")
async def menu_admin(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    uid=cq.from_user.id
    role=get_user_role(uid)
    if role not in ('owner','moderator'):
        # support gets support panel only
        if role == 'support':
            await support_panel(cq); return
        await cq.answer("Нет доступа", show_alert=True)
        return
    rows=[
        [InlineKeyboardButton(text="👥 Пользователи", callback_data="adm_users")],
        [InlineKeyboardButton(text="🎮 Управление играми", callback_data="adm_games"), InlineKeyboardButton(text="🎲 Вероятности", callback_data="adm_probs")],
        [InlineKeyboardButton(text="🎟 Промокоды", callback_data="adm_promos"), InlineKeyboardButton(text="💰 Пополнить/Вывести", callback_data="adm_balance")],
        [InlineKeyboardButton(text="🚫 Баны", callback_data="adm_bans"), InlineKeyboardButton(text="🎧 Техподдержка", callback_data="adm_support")],
        [InlineKeyboardButton(text="👑 Управление ролями", callback_data="adm_roles"), InlineKeyboardButton(text="🎁 Розыгрыши", callback_data="adm_giveaways")],
        [InlineKeyboardButton(text="💼 Вакансии", callback_data="adm_vacancies"), InlineKeyboardButton(text="📋 Задания", callback_data="adm_tasks")],
        [InlineKeyboardButton(text="📈 Статистика", callback_data="adm_stats"), InlineKeyboardButton(text="⚙️ Настройки бота", callback_data="adm_settings")],
    ]
    # moderators see limited
    if role == 'moderator':
        rows=[
            [InlineKeyboardButton(text="👥 Пользователи", callback_data="adm_users")],
            [InlineKeyboardButton(text="🎮 Управление играми", callback_data="adm_games"), InlineKeyboardButton(text="🎲 Вероятности", callback_data="adm_probs")],
            [InlineKeyboardButton(text="🎟 Промокоды", callback_data="adm_promos"), InlineKeyboardButton(text="💰 Пополнить/Вывести", callback_data="adm_balance")],
            [InlineKeyboardButton(text="🚫 Баны", callback_data="adm_bans"), InlineKeyboardButton(text="🎧 Техподдержка", callback_data="adm_support")],
            [InlineKeyboardButton(text="🎁 Розыгрыши", callback_data="adm_giveaways"), InlineKeyboardButton(text="📈 Статистика", callback_data="adm_stats")],
        ]
    await safe_edit(cq, f"👑 <b>Административная панель</b>\nРоль: <b>{role_label(role)}</b>", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cq.answer()
@router.callback_query(F.data == "adm_active_withdrawals")
async def adm_active_withdrawals(cq: CallbackQuery):
    if not is_admin(cq.from_user.id):
        await cq.answer("⛔", show_alert=True)
        return
    wds = db_get_pending_withdrawals()
    text = f"📤 <b>Активные выводы</b> — в ожидании: <b>{len(wds)}</b>\n\n"
    rows = []
    if not wds:
        text += "<i>Активных заявок на вывод нет.</i>"
    else:
        for w in wds[:25]:
            u = db_get_user(w["user_id"])
            uname = f"@{u['username']}" if u and u["username"] else f"id{w['user_id']}"
            text += f"• #{w['id']} {uname} — <b>{w['amount']:.2f}₽</b> | {w['bank']} | {w['phone']}\n"
            rows.append(
                [
                    InlineKeyboardButton(text=f"✅ Выплатить #{w['id']}", callback_data=f"wd_paid_{w['id']}"),
                    InlineKeyboardButton(text=f"❌ Отклонить #{w['id']}", callback_data=f"wd_no_{w['id']}"),
                ]
            )
    rows.append([InlineKeyboardButton(text="⬅️ В админ меню", callback_data="menu_admin")])
    await safe_edit(cq, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cq.answer()

@router.callback_query(F.data == "adm_promo")
async def adm_promo(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    if not is_admin(cq.from_user.id):
        return
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="➕ Создать промокод", callback_data="adm_promo_create")],
            [InlineKeyboardButton(text="📋 Список промокодов", callback_data="adm_promo_list")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_admin")],
        ]
    )
    await safe_edit(cq, "🎟 <b>Управление промокодами</b>", reply_markup=kb)
    await cq.answer()

@router.callback_query(F.data == "adm_promo_create")
async def adm_promo_create(cq: CallbackQuery, state: FSMContext):
    if not is_admin(cq.from_user.id):
        return
    await state.set_state(AdminPromoCreate.input_data)
    await safe_edit(
        cq,
        "➕ <b>Создание промокода</b>\n\n"
        "Форматы:\n"
        "• Бонус <b>+N% к пополнению</b>: <code>КОД +15% [СРОК]</code> — например <code>DEP15 +15% 7d</code>\n"
        "• Фикс на баланс: <code>КОД 100 [СРОК]</code> — например <code>VIP100 100 3d</code>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="adm_promo")]]),
    )
    await cq.answer()

@router.message(AdminPromoCreate.input_data)
async def adm_promo_create_msg(msg: Message, state: FSMContext):
    if not is_admin(msg.from_user.id):
        return
    parts = (msg.text or "").strip().split()
    if len(parts) < 2:
        await msg.answer("Неверный формат.")
        return
    code = parts[0].upper()
    val_token = parts[1].replace(",", ".")
    expires_at = time.time() + parse_duration_arg(parts[2]) if len(parts) >= 3 and parse_duration_arg(parts[2]) else None

    if val_token.endswith("%"):
        try:
            bonus_pct = float(val_token[:-1].lstrip("+"))
        except ValueError:
            await msg.answer("Некорректный процент.")
            return
        if bonus_pct <= 0:
            await msg.answer("Процент должен быть > 0.")
            return
        ok = db_promo_add(code, 0.0, bonus_pct=bonus_pct, expires_at=expires_at)
        await state.clear()
        await msg.answer(f"✅ Промокод <code>{code}</code> на <b>+{bonus_pct:g}% к пополнению</b> создан!" if ok else "❌ Такой код уже существует.")
        return

    try:
        amount = float(val_token.lstrip("+"))
    except ValueError:
        await msg.answer("Некорректная сумма.")
        return
    ok = db_promo_add(code, amount, bonus_pct=0.0, expires_at=expires_at)
    await state.clear()
    await msg.answer(f"✅ Промокод <code>{code}</code> на <b>{amount:.2f}₽</b> создан!" if ok else "❌ Такой код уже существует.")

@router.callback_query(F.data == "adm_promo_list")
async def adm_promo_list(cq: CallbackQuery):
    promos = db_promo_list()
    txt = "🎟 <b>Промокоды:</b>\n\n"
    rows = []
    for p in promos:
        b_pct = float(p["bonus_pct"] or 0.0)
        desc = f"+{b_pct:g}% к пополнению" if b_pct > 0 else f"{p['amount']:.2f}₽"
        txt += f"• <code>{p['code']}</code> → <b>{desc}</b> — {format_promo_expiry(p['expires_at'])}\n"
        rows.append([InlineKeyboardButton(text=f"🗑 Удалить {p['code']}", callback_data=f"adm_promo_del_{p['id']}")])
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="adm_promo")])
    await safe_edit(cq, txt, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cq.answer()

@router.callback_query(F.data.startswith("adm_promo_del_"))
async def adm_promo_del_cb(cq: CallbackQuery):
    db_promo_del(int(cq.data.split("_")[3]))
    await adm_promo_list(cq)

@router.callback_query(F.data == "adm_partners")
async def adm_partners(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    if not is_admin(cq.from_user.id):
        return
    partners = db_partner_list()
    txt = "🤝 <b>Партнёры бота</b>\n\n"
    rows = [[InlineKeyboardButton(text="➕ Добавить партнёра", callback_data="adm_partner_add")]]
    for p in partners:
        txt += f"• <b>{p['title']}</b> — {p['url']}\n"
        rows.append([InlineKeyboardButton(text=f"🗑 Удалить {p['title']}", callback_data=f"adm_partner_del_{p['id']}")])
    rows.append([InlineKeyboardButton(text="⬅️ В админ меню", callback_data="menu_admin")])
    await safe_edit(cq, txt, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cq.answer()

@router.callback_query(F.data == "adm_partner_add")
async def adm_partner_add(cq: CallbackQuery, state: FSMContext):
    await state.set_state(AdminPartnerCreate.data)
    await safe_edit(
        cq,
        "Введите данные партнёра через символ <code>|</code>:\n"
        "<code>Название | https://t.me/link | Краткое описание</code>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="adm_partners")]]),
    )
    await cq.answer()

@router.message(AdminPartnerCreate.data)
async def adm_partner_save(msg: Message, state: FSMContext):
    if not is_admin(msg.from_user.id):
        return
    parts = [x.strip() for x in (msg.text or "").split("|")]
    if len(parts) < 2:
        await msg.answer("Формат: <code>Название | https://... | Описание</code>")
        return
    title, url = parts[0], parts[1]
    desc = parts[2] if len(parts) > 2 else ""
    db_partner_add(title, url, desc)
    await state.clear()
    await msg.answer(f"✅ Партнёр «<b>{title}</b>» добавлен!", reply_markup=admin_menu_kb())

@router.callback_query(F.data.startswith("adm_partner_del_"))
async def adm_partner_del(cq: CallbackQuery):
    db_partner_del(int(cq.data.split("_")[3]))
    await adm_partners(cq, state=None)

@router.callback_query(F.data == "staff_users")
async def staff_users(cq: CallbackQuery):
    if not can_manage_events_or_announce(cq.from_user.id):
        return
    users = db_get_users_balances(50)
    txt = "👥 <b>Балансы пользователей</b>\n\n"
    for i, u in enumerate(users, 1):
        uname = f"@{u['username']}" if u["username"] else f"id{u['user_id']}"
        txt += f"{i}. {uname} <code>{u['user_id']}</code> — <b>{u['balance']:.2f}₽</b>\n"
    await safe_edit(cq, txt, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_admin")]]))
    await cq.answer()

@router.callback_query(F.data == "adm_bal_start")
async def adm_bal_start(cq: CallbackQuery, state: FSMContext):
    await state.set_state(AdminBalanceEdit.user_query)
    await safe_edit(cq, "Введите @username или ID пользователя:", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_admin")]]))
    await cq.answer()

@router.message(AdminBalanceEdit.user_query)
async def adm_bal_user(msg: Message, state: FSMContext):
    u = db_find_user(msg.text or "")
    if not u:
        await msg.answer("❌ Пользователь не найден.")
        return
    await state.update_data(target_uid=u["user_id"])
    await state.set_state(AdminBalanceEdit.delta)
    await msg.answer(f"Баланс {u['balance']:.2f}₽. Введите изменение — например +500 или -100:")

@router.message(AdminBalanceEdit.delta)
async def adm_bal_delta(msg: Message, state: FSMContext):
    try:
        delta = round(float((msg.text or "").replace(",", ".").strip()), 2)
    except ValueError:
        await msg.answer("Введите число.")
        return
    uid = (await state.get_data()).get("target_uid")
    db_change_balance(uid, delta)
    await state.clear()
    await msg.answer(f"✅ Баланс изменён на {delta:+.2f}₽.", reply_markup=admin_menu_kb())

@router.callback_query(F.data == "adm_luck_start")
async def adm_luck_start(cq: CallbackQuery, state: FSMContext):
    await state.set_state(AdminLuckEdit.user_query)
    await safe_edit(cq, "Введите @username или ID для изменения шанса 0–100:", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_admin")]]))
    await cq.answer()

@router.callback_query(F.data == "adm_luck_all")
async def adm_luck_all(cq: CallbackQuery, state: FSMContext):
    if not is_admin(cq.from_user.id):
        await cq.answer("⛔", show_alert=True)
        return
    await state.set_state(AdminAllLuck.luck_pct)
    await safe_edit(
        cq,
        "📉 <b>Шанс для всех пользователей</b>\n\nВведите процент от 0 до 100:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_admin")]]),
    )
    await cq.answer()

@router.message(AdminAllLuck.luck_pct)
async def adm_luck_all_pct(msg: Message, state: FSMContext):
    if not is_admin(msg.from_user.id):
        return
    try:
        pct = float((msg.text or "").replace(",", ".").strip())
    except ValueError:
        await msg.answer("Введите число от 0 до 100.")
        return
    if pct < 0 or pct > 100:
        await msg.answer("Процент должен быть от 0 до 100.")
        return
    count = db_set_all_users_luck(pct, exclude_admin=True)
    await state.clear()
    await msg.answer(
        f"✅ Шанс установлен на <b>{pct:g}%</b> для <b>{count}</b> пользователей.",
        reply_markup=admin_menu_kb(),
    )

@router.message(AdminLuckEdit.user_query)
async def adm_luck_user(msg: Message, state: FSMContext):
    u = db_find_user(msg.text or "")
    if not u:
        await msg.answer("❌ Не найден.")
        return
    await state.update_data(luck_uid=u["user_id"])
    await state.set_state(AdminLuckEdit.luck_pct)
    await msg.answer("Введите процент шанса от 0 до 100:")

@router.message(AdminLuckEdit.luck_pct)
async def adm_luck_pct(msg: Message, state: FSMContext):
    pct = float((msg.text or "100").replace(",", ".").strip())
    uid = (await state.get_data()).get("luck_uid")
    db_set_user_luck(uid, pct)
    await state.clear()
    await msg.answer(f"✅ Шанс установлен: {pct:g}%.", reply_markup=admin_menu_kb())

@router.callback_query(F.data == "adm_ban_start")
async def adm_ban_start(cq: CallbackQuery, state: FSMContext):
    await state.set_state(AdminBanManage.user_query)
    await safe_edit(cq, "Введите @username или ID для бана/разбана:", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_admin")]]))
    await cq.answer()

@router.message(AdminBanManage.user_query)
async def adm_ban_toggle(msg: Message, state: FSMContext):
    u = db_find_user(msg.text or "")
    if not u:
        await msg.answer("❌ Не найден.")
        return
    new_b = 0 if u["banned"] else 1
    db_set_user_banned(u["user_id"], new_b)
    await state.clear()
    await msg.answer("✅ Забанен." if new_b else "✅ Разбанен.", reply_markup=admin_menu_kb())

@router.callback_query(F.data == "staff_broadcast")
async def staff_broadcast_start(cq: CallbackQuery, state: FSMContext):
    await state.update_data(broadcast_premium=False)
    await state.set_state(StaffBroadcast.title_desc)
    await safe_edit(cq, "Введите <code>Заголовок, Текст объявления</code>:", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_admin")]]))
    await cq.answer()

@router.callback_query(F.data == "staff_broadcast_premium")
async def staff_broadcast_premium_start(cq: CallbackQuery, state: FSMContext):
    if not is_admin(cq.from_user.id):
        await cq.answer("⛔", show_alert=True)
        return
    await state.update_data(broadcast_premium=True)
    await state.set_state(StaffBroadcast.title_desc)
    await safe_edit(
        cq,
        "✨ <b>Премиум-рассылка</b>\n\n"
        "Введите <code>Заголовок, Текст</code>.\n"
        "Можно использовать обычные или Telegram-премиум эмодзи и HTML <code>&lt;tg-emoji emoji-id=\"ID\"&gt;текст&lt;/tg-emoji&gt;</code>:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_admin")]]),
    )
    await cq.answer()

@router.message(StaffBroadcast.title_desc)
async def staff_broadcast_td(msg: Message, state: FSMContext):
    if not msg.text or "," not in msg.text:
        await msg.answer("Формат: <code>Заголовок, Текст</code>")
        return
    title, desc = [x.strip() for x in msg.text.split(",", 1)]
    data = await state.get_data()
    premium = bool(data.get("broadcast_premium"))
    await state.clear()
    users = db_get_all_users()
    sent = 0
    for u in users:
        try:
            prefix = "✨ 💎 <b>ПРЕМИУМ-РАССЫЛКА</b> 💎 ✨\n\n" if premium else "📢 "
            await msg.bot.send_message(u["user_id"], f"{prefix}<b>{title}</b> — {SHOP_NAME}\n\n{desc}")
            sent += 1
        except Exception:
            pass
    await msg.answer(f"✅ Отправлено {sent} пользователям.", reply_markup=admin_menu_kb())

def raffle_rules_text() -> str:
    return (
        "🎫 <b>НОВОГОДНИЙ РОЗЫГРЫШ LewinShop</b>\n\n"
        "🏆 <b>Призы:</b>\n"
        "• 500₽ на баланс\n"
        "• 1500₽ на баланс\n"
        "• 1500₽ на баланс\n"
        "• 👑 5000₽ на баланс\n\n"
        "<b>Как принять участие❓</b>\n"
        "1. Пополнить баланс от 250₽ (в любом из ботов — @lewin_robot @Lebett_bot)\n"
        "2. 250₽ = 1🎫\n"
        "3. Чем больше билетов, тем больше шанс 🎫\n\n"
        "✨ Можно также оставить заявку на билет в боте.\n"
        "Администратор проверит заявку и решит: Да или Нет.\n\n"
        "📅 Итоги: <b>1 января в 00:00</b> — итоги будут в каналах.\n\n"
        "Билеты учитываются честно: один билет = одна позиция в розыгрыше. "
        "Победителей может выбрать администратор из активных участников.\n\n"
        "Всем удачи😎"
    )

@router.callback_query(F.data == "raffle_menu")
async def raffle_menu(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    u = db_get_user(cq.from_user.id)
    tickets = db_get_raffle_tickets(cq.from_user.id)
    req = db_get_raffle_request(cq.from_user.id)
    req_status = req["status"] if req else None
    if req_status == "approved":
        request_text = "✅ Заявка одобрена"
    elif req_status == "pending":
        request_text = "⏳ Заявка на рассмотрении"
    elif req_status == "declined":
        request_text = "❌ Предыдущая заявка отклонена"
    else:
        request_text = "📝 Заявка ещё не отправлялась"

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🎫 Подать заявку на билет", callback_data="raffle_request")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="back_menu")],
        ]
    )
    await safe_edit(
        cq,
        raffle_rules_text()
        + f"\n\n👤 <b>Ваши билеты:</b> <code>{tickets}</code>\n{request_text}",
        reply_markup=kb,
    )
    await cq.answer()

@router.callback_query(F.data == "raffle_request")
async def raffle_request(cq: CallbackQuery):
    req = db_get_raffle_request(cq.from_user.id)
    if req and req["status"] == "approved":
        await cq.answer("Заявка уже одобрена", show_alert=True)
        return
    if req and req["status"] == "pending":
        await cq.answer("Заявка уже отправлена", show_alert=True)
        return
    db_create_raffle_request(cq.from_user.id, cq.from_user.username)
    uname = f"@{cq.from_user.username}" if cq.from_user.username else cq.from_user.full_name
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Да", callback_data=f"raffle_req_yes_{cq.from_user.id}"),
                InlineKeyboardButton(text="❌ Нет", callback_data=f"raffle_req_no_{cq.from_user.id}"),
            ]
        ]
    )
    try:
        await cq.bot.send_message(
            ADMIN_ID,
            f"🎫 <b>Заявка на билет в розыгрыш</b>\n\n"
            f"Пользователь: {uname}\nID: <code>{cq.from_user.id}</code>\n"
            f"Билетов сейчас: <b>{db_get_raffle_tickets(cq.from_user.id)}</b>",
            reply_markup=kb,
        )
    except Exception as exc:
        logging.warning(f"raffle request send failed: {exc}")
    await safe_edit(
        cq,
        "✅ Заявка отправлена администраторам.\n⏳ Ожидайте решение.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="raffle_menu")]]),
    )
    await cq.answer()

@router.callback_query(F.data.startswith("raffle_req_yes_"))
async def raffle_request_yes(cq: CallbackQuery):
    if not is_admin(cq.from_user.id):
        await cq.answer("⛔", show_alert=True)
        return
    uid = int(cq.data.rsplit("_", 1)[1])
    req = db_get_raffle_request(uid)
    if not req or req["status"] != "pending":
        await cq.answer("Заявка уже обработана", show_alert=True)
        return
    db_set_raffle_request_status(uid, "approved")
    total = db_add_raffle_tickets(uid, 1)
    try:
        await cq.bot.send_message(uid, f"✅ Ваша заявка одобрена!\n🎫 Начислен 1 билет (всего: {total}).")
    except Exception:
        pass
    await cq.message.edit_text((cq.message.text or "") + "\n\n✅ Одобрено — 1 билет начислен")
    await cq.answer()

@router.callback_query(F.data.startswith("raffle_req_no_"))
async def raffle_request_no(cq: CallbackQuery):
    if not is_admin(cq.from_user.id):
        await cq.answer("⛔", show_alert=True)
        return
    uid = int(cq.data.rsplit("_", 1)[1])
    req = db_get_raffle_request(uid)
    if not req or req["status"] != "pending":
        await cq.answer("Заявка уже обработана", show_alert=True)
        return
    db_set_raffle_request_status(uid, "declined")
    try:
        await cq.bot.send_message(uid, "❌ Заявка на билет отклонена администратором.")
    except Exception:
        pass
    await cq.message.edit_text((cq.message.text or "") + "\n\n❌ Отклонено")
    await cq.answer()

@router.callback_query(F.data == "adm_raffle")
async def adm_raffle_menu(cq: CallbackQuery):
    if not is_admin(cq.from_user.id):
        await cq.answer("⛔", show_alert=True)
        return
    users = db_get_raffle_users(50)
    pending = db_get_pending_raffle_requests(25)
    text = "🎫 <b>Управление розыгрышем</b>\n\n"
    text += f"<b>Участники / билеты:</b> <code>{len(users)}</code>\n"
    for i, u in enumerate(users[:25], 1):
        uname = f"@{u['username']}" if u["username"] else f"id{u['user_id']}"
        text += f"{i}. {uname} — <b>{u['raffle_tickets']}</b> 🎫\n"
    text += f"\n<b>Новых заявок:</b> <code>{len(pending)}</code>"
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🏆 Выбрать победителя", callback_data="raffle_choose_winner")],
            [InlineKeyboardButton(text="👥 Все участники и билеты", callback_data="raffle_all_users")],
            [InlineKeyboardButton(text="📣 Итоги в канале", callback_data="raffle_announce")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_admin")],
        ]
    )
    await safe_edit(cq, text, reply_markup=kb)
    await cq.answer()

@router.callback_query(F.data == "raffle_all_users")
async def raffle_all_users(cq: CallbackQuery):
    if not is_admin(cq.from_user.id):
        await cq.answer("⛔", show_alert=True)
        return
    users = db_get_raffle_users(100)
    text = "👥 <b>Все участники розыгрыша</b>\n\n"
    for i, u in enumerate(users, 1):
        uname = f"@{u['username']}" if u["username"] else f"id{u['user_id']}"
        text += f"{i}. {uname} <code>{u['user_id']}</code> — <b>{u['raffle_tickets']}</b> 🎫\n"
    if not users:
        text += "<i>Участников пока нет.</i>"
    await safe_edit(
        cq,
        text,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="adm_raffle")]]),
    )
    await cq.answer()

@router.callback_query(F.data == "raffle_choose_winner")
async def raffle_choose_winner(cq: CallbackQuery, state: FSMContext):
    if not is_admin(cq.from_user.id):
        await cq.answer("⛔", show_alert=True)
        return
    await state.set_state(AdminRaffleWinner.user_query)
    await safe_edit(
        cq,
        "🏆 <b>Выбор победителя</b>\n\nВведите @username или ID пользователя:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="adm_raffle")]]),
    )
    await cq.answer()

@router.message(AdminRaffleWinner.user_query)
async def raffle_winner_user(msg: Message, state: FSMContext):
    if not is_admin(msg.from_user.id):
        return
    u = db_find_user(msg.text or "")
    if not u:
        await msg.answer("❌ Пользователь не найден.")
        return
    await state.update_data(raffle_winner_uid=u["user_id"])
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="500₽", callback_data="raffle_prize_500")],
            [InlineKeyboardButton(text="1500₽", callback_data="raffle_prize_1500a")],
            [InlineKeyboardButton(text="1500₽", callback_data="raffle_prize_1500b")],
            [InlineKeyboardButton(text="👑 5000₽", callback_data="raffle_prize_5000")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="adm_raffle")],
        ]
    )
    await msg.answer(
        f"Победитель: <b>{u['username'] or u['user_id']}</b>\nБилетов: <b>{db_get_raffle_tickets(u['user_id'])}</b>\n\nВыберите приз:",
        reply_markup=kb,
    )

async def award_raffle_prize(cq: CallbackQuery, state: FSMContext, prize: float, title: str):
    data = await state.get_data()
    uid = data.get("raffle_winner_uid")
    if not uid:
        await cq.answer("Пользователь не выбран", show_alert=True)
        return
    year = datetime.now().year
    if not db_add_raffle_winner(year, uid, prize, title):
        await cq.answer("Такой приз уже выдан", show_alert=True)
        return
    await state.clear()
    u = db_get_user(uid)
    uname = f"@{u['username']}" if u and u["username"] else f"id{uid}"
    try:
        await cq.bot.send_message(
            uid,
            f"🏆 Поздравляем! Вы выиграли в розыгрыше!\n"
            f"🎁 Приз: <b>{title}</b>\n"
            f"На баланс начислено: <b>{prize:.0f}₽</b>",
        )
    except Exception:
        pass
    await safe_edit(
        cq,
        f"✅ Победитель <b>{uname}</b> выбран.\n"
        f"Приз <b>{title}</b> начислен на баланс.",
        reply_markup=admin_menu_kb(),
    )
    await cq.answer()

@router.callback_query(F.data == "raffle_prize_500")
async def raffle_prize_500(cq: CallbackQuery, state: FSMContext):
    await award_raffle_prize(cq, state, 500.0, "500₽")

@router.callback_query(F.data == "raffle_prize_1500a")
async def raffle_prize_1500a(cq: CallbackQuery, state: FSMContext):
    await award_raffle_prize(cq, state, 1500.0, "1500₽")

@router.callback_query(F.data == "raffle_prize_1500b")
async def raffle_prize_1500b(cq: CallbackQuery, state: FSMContext):
    await award_raffle_prize(cq, state, 1500.0, "1500₽ #2")

@router.callback_query(F.data == "raffle_prize_5000")
async def raffle_prize_5000(cq: CallbackQuery, state: FSMContext):
    await award_raffle_prize(cq, state, 5000.0, "👑 5000₽")

@router.callback_query(F.data == "raffle_announce")
async def raffle_announce(cq: CallbackQuery):
    if not is_admin(cq.from_user.id):
        await cq.answer("⛔", show_alert=True)
        return
    text = (
        "🏁 <b>ИТОГИ НОВОГОДНЕГО РОЗЫГРЫША</b>\n\n"
        "Призы будут объявлены и выданы победителям.\n"
        "Спасибо всем за участие! 😎"
    )
    try:
        await cq.bot.send_message(CHANNEL_ID, text)
        await safe_edit(cq, "✅ Итоги отправлены в канал.", reply_markup=admin_menu_kb())
    except Exception as exc:
        await safe_edit(cq, f"❌ Не удалось отправить итог в канал:\n{exc}", reply_markup=admin_menu_kb())
    await cq.answer()

async def raffle_new_year_scheduler(bot: Bot):
    while True:
        now = datetime.now()
        next_year = now.year + 1
        target = datetime(next_year, 1, 1, 0, 0, 0)
        delay = max(1.0, (target - now).total_seconds())
        await asyncio.sleep(delay)
        year = target.year - 1
        c = db_conn()
        exists = c.execute("SELECT 1 FROM raffle_runs WHERE year=?", (year,)).fetchone()
        c.close()
        if exists:
            continue
        c = db_conn()
        c.execute("INSERT OR IGNORE INTO raffle_runs(year) VALUES(?)", (year,))
        c.commit()
        c.close()
        text = raffle_rules_text() + "\n\n🏁 <b>ИТОГИ РОЗЫГРЫША УЖЕ ОБЪЯВЛЕНЫ АДМИНИСТРАЦИЕЙ.</b>"
        try:
            await bot.send_message(CHANNEL_ID, text)
        except Exception as exc:
            logging.warning(f"raffle scheduled announcement failed: {exc}")
        await asyncio.sleep(60)

API_ONLINE_USERS: dict[int, float] = {}
WEBAPP_DIR = os.path.join(os.path.dirname(__file__), "webapp")

def verify_telegram_init_data(init_data: str) -> dict | None:
    if not init_data or not BOT_TOKEN:
        return None
    try:
        pairs = parse_qs(init_data, keep_blank_values=True)
        if "hash" not in pairs or len(pairs["hash"]) != 1:
            return None
        values = {
            k: v[0]
            for k, v in pairs.items()
            if k != "hash"
        }
        auth_date = int(values.get("auth_date", "0"))
        if auth_date <= 0 or auth_date > time.time() + 60 or time.time() - auth_date > 86400:
            return None
        data_check_string = "\n".join(
            f"{key}={values[key]}" for key in sorted(values)
        )
        secret_key = hmac.new(
            b"WebAppData",
            BOT_TOKEN.encode("utf-8"),
            hashlib.sha256,
        ).digest()
        digest = hmac.new(
            secret_key,
            data_check_string.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(digest, pairs["hash"][0]):
            return None
        user_data = json.loads(values["user"])
        if not isinstance(user_data, dict) or not str(user_data.get("id", "")).isdigit():
            return None
        return user_data
    except Exception:
        return None

def get_api_user(request: web.Request) -> dict | None:
    init_data = request.headers.get("X-Telegram-Init-Data", "")
    user_data = verify_telegram_init_data(init_data)
    if not user_data:
        return None
    uid = int(user_data["id"])
    API_ONLINE_USERS[uid] = time.time()
    u = db_get_user(uid)
    if u:
        u = dict(u)
    else:
        u = {
            "user_id": uid,
            "username": user_data.get("username"),
            "registered": 0,
            "banned": 0,
            "points": 0,
            "created_at": None,
        }
    if u.get("banned"):
        return None
    u["_telegram_user"] = user_data
    return u

async def api_state(request: web.Request):
    u = get_api_user(request)
    if not u:
        return web.json_response({"ok": False, "error": "Откройте приложение внутри Telegram"}, status=401)

    uid = int(u["user_id"])
    now = time.time()
    stale = [key for key, seen in API_ONLINE_USERS.items() if now - seen > 300]
    for key in stale:
        API_ONLINE_USERS.pop(key, None)

    c = db_conn()
    activity = c.execute(
        "SELECT kind, title, points_delta, created_at FROM miniapp_activity "
        "WHERE user_id=? ORDER BY id DESC LIMIT 12",
        (uid,),
    ).fetchall()
    games_played = c.execute(
        "SELECT COUNT(*) AS count FROM miniapp_activity WHERE user_id=? AND kind IN ('arcade','pvp')",
        (uid,),
    ).fetchone()["count"]
    game_stats = c.execute(
        "SELECT game_id, plays, best_score, wins FROM miniapp_game_stats WHERE user_id=?",
        (uid,),
    ).fetchall()
    favorites = c.execute(
        "SELECT game_id FROM miniapp_favorites WHERE user_id=? ORDER BY created_at DESC",
        (uid,),
    ).fetchall()
    inventory = c.execute(
        "SELECT item_id, item_name, claimed_at FROM miniapp_inventory WHERE user_id=? ORDER BY claimed_at DESC",
        (uid,),
    ).fetchall()
    leaderboard = c.execute(
        "SELECT user_id, username, xp, points, wins FROM users "
        "WHERE registered=1 AND COALESCE(banned,0)=0 "
        "ORDER BY COALESCE(xp,0) DESC, COALESCE(points,0) DESC, COALESCE(wins,0) DESC "
        "LIMIT 20"
    ).fetchall()
    c.close()

    telegram_user = u["_telegram_user"]
    points = int(u.get("points") or 0)
    xp = int(u.get("xp") or 0)
    wins = int(u.get("wins") or 0)
    total_level = xp // 100 + 1
    game_stats_map = {
        row["game_id"]: {
            "plays": int(row["plays"]),
            "best_score": int(row["best_score"]),
            "wins": int(row["wins"]),
        }
        for row in game_stats
    }
    referral_count = db_get_referral_count(uid)
    achievements = []
    if u.get("registered"):
        achievements.append({"id": "welcome", "title": "Первый шаг", "description": "Аккаунт LewinShop создан"})
    if int(games_played) >= 5:
        achievements.append({"id": "arcade_fan", "title": "Игровой ритм", "description": "Завершено 5 игровых раундов"})
    if points >= 100:
        achievements.append({"id": "point_collector", "title": "Коллекционер очков", "description": "Набрано 100 бесплатных очков"})
    if wins >= 10:
        achievements.append({"id": "champion", "title": "Чемпион", "description": "10 побед в подтверждённых матчах"})
    ranked_users = [
        {
            "rank": index,
            "username": row["username"] or "Игрок",
            "xp": int(row["xp"] or 0),
            "points": int(row["points"] or 0),
            "wins": int(row["wins"] or 0),
            "is_you": int(row["user_id"]) == uid,
        }
        for index, row in enumerate(leaderboard, start=1)
    ]
    bot_username = request.app.get("bot_username", "")
    return web.json_response({
        "ok": True,
        "user": {
            "id": uid,
            "username": telegram_user.get("username") or u.get("username"),
            "first_name": telegram_user.get("first_name", ""),
            "last_name": telegram_user.get("last_name", ""),
            "photo_url": telegram_user.get("photo_url", ""),
            "registered": bool(u.get("registered")),
            "created_at": u.get("created_at"),
        },
        "points": points,
        "xp": xp,
        "level": total_level,
        "wins": wins,
        "profile": {
            "referrals": referral_count,
            "games_played": int(games_played),
            "gifts_received": len(inventory),
            "achievements": achievements,
            "game_stats": game_stats_map,
            "favorites": [row["game_id"] for row in favorites],
            "inventory": [dict(row) for row in inventory],
        },
        "leaderboard": ranked_users,
        "activity": [dict(row) for row in activity],
        "online": max(len(API_ONLINE_USERS), 1),
        "referral_link": f"https://t.me/{bot_username}?start=ref_{uid}" if bot_username else "",
    })

def award_miniapp_points(uid: int, claim_key: str, points: int, title: str, kind: str) -> dict:
    claim_date = datetime.now(timezone.utc).date().isoformat()
    c = db_conn()
    try:
        c.execute("BEGIN IMMEDIATE")
        user = c.execute(
            "SELECT registered, banned FROM users WHERE user_id=?",
            (uid,),
        ).fetchone()
        if not user or not user["registered"] or user["banned"]:
            c.rollback()
            return {"ok": False, "error": "Сначала завершите регистрацию в боте"}

        claimed = c.execute(
            "SELECT 1 FROM miniapp_daily_claims WHERE user_id=? AND claim_key=? AND claim_date=?",
            (uid, claim_key, claim_date),
        ).fetchone()
        if claimed:
            c.rollback()
            return {"ok": False, "error": "Вы уже получили эту награду сегодня"}

        c.execute(
            "INSERT INTO miniapp_daily_claims(user_id, claim_key, claim_date, points) VALUES(?,?,?,?)",
            (uid, claim_key, claim_date, points),
        )
        c.execute(
            "UPDATE users SET points=COALESCE(points,0)+? WHERE user_id=?",
            (points, uid),
        )
        c.execute(
            "INSERT INTO miniapp_activity(user_id,kind,title,points_delta) VALUES(?,?,?,?)",
            (uid, kind, title, points),
        )
        balance = c.execute("SELECT points FROM users WHERE user_id=?", (uid,)).fetchone()["points"]
        c.commit()
        return {"ok": True, "points_earned": points, "points": int(balance), "message": title}
    except sqlite3.IntegrityError:
        c.rollback()
        return {"ok": False, "error": "Вы уже получили эту награду сегодня"}
    finally:
        c.close()

async def api_action(request: web.Request):
    u = get_api_user(request)
    if not u:
        return web.json_response({"ok": False, "error": "Откройте приложение внутри Telegram"}, status=401)
    if not u.get("registered"):
        return web.json_response({"ok": False, "error": "Сначала завершите регистрацию в боте"}, status=403)

    uid = int(u["user_id"])
    try:
        payload = await request.json()
    except (json.JSONDecodeError, web.HTTPBadRequest):
        return web.json_response({"ok": False, "error": "Неверный запрос"}, status=400)
    if not isinstance(payload, dict):
        return web.json_response({"ok": False, "error": "Неверный запрос"}, status=400)
    action = str(payload.get("action", "")).strip()

    claim_actions = {
        "daily_bonus": ("daily_bonus", 25, "Ежедневный бонус", "bonus"),
        "free_case": ("daily_case", 15, "Набор дня", "case"),
    }
    if action in claim_actions:
        claim_key, points, title, kind = claim_actions[action]
        result = award_miniapp_points(uid, claim_key, points, title, kind)
        return web.json_response(result, status=200 if result["ok"] else 409)

    if action == "toggle_favorite":
        game = str(payload.get("game", "")).strip()
        if game not in GAMES:
            return web.json_response({"ok": False, "error": "Неизвестная игра"}, status=400)
        c = db_conn()
        c.execute("BEGIN IMMEDIATE")
        favorite = c.execute(
            "SELECT 1 FROM miniapp_favorites WHERE user_id=? AND game_id=?",
            (uid, game),
        ).fetchone()
        if favorite:
            c.execute("DELETE FROM miniapp_favorites WHERE user_id=? AND game_id=?", (uid, game))
            is_favorite = False
        else:
            c.execute("INSERT INTO miniapp_favorites(user_id,game_id) VALUES(?,?)", (uid, game))
            is_favorite = True
        c.commit()
        c.close()
        return web.json_response({"ok": True, "game": game, "favorite": is_favorite})

    return web.json_response({"ok": False, "error": "Неизвестное действие"}, status=400)

def _utc_day_index() -> int:
    return datetime.now(timezone.utc).date().toordinal()

async def api_game_start(request: web.Request):
    user = get_api_user(request)
    if not user:
        return web.json_response({"ok": False, "error": "Откройте приложение внутри Telegram"}, status=401)
    if not user.get("registered"):
        return web.json_response({"ok": False, "error": "Сначала завершите регистрацию в боте"}, status=403)
    try:
        payload = await request.json()
    except (json.JSONDecodeError, web.HTTPBadRequest):
        return web.json_response({"ok": False, "error": "Неверный запрос"}, status=400)
    if not isinstance(payload, dict):
        return web.json_response({"ok": False, "error": "Неверный запрос"}, status=400)

    game_id = str(payload.get("game", "")).strip()
    if game_id == "pvp_arena":
        return web.json_response({"ok": False, "error": "Для PvP используйте поиск соперника"}, status=400)
    module = GAMES.get(game_id)
    if not module:
        return web.json_response({"ok": False, "error": "Неизвестная игра"}, status=400)

    uid = int(user["user_id"])
    now = time.time()
    c = db_conn()
    c.execute("BEGIN IMMEDIATE")
    c.execute(
        "UPDATE miniapp_game_sessions SET status='expired' "
        "WHERE user_id=? AND status='active' AND started_at<?",
        (uid, now - 600),
    )
    latest = c.execute(
        "SELECT started_at FROM miniapp_game_sessions WHERE user_id=? ORDER BY started_at DESC LIMIT 1",
        (uid,),
    ).fetchone()
    if latest and now - float(latest["started_at"]) < 1:
        c.rollback()
        c.close()
        return web.json_response({"ok": False, "error": "Подождите секунду перед следующим раундом"}, status=429)

    challenge = module.create(random.SystemRandom(), _utc_day_index())
    session_id = uuid.uuid4().hex
    c.execute(
        "INSERT INTO miniapp_game_sessions(session_id,user_id,game_id,challenge_json,started_at) "
        "VALUES(?,?,?,?,?)",
        (session_id, uid, game_id, json.dumps(challenge, ensure_ascii=False), now),
    )
    c.commit()
    c.close()
    return web.json_response({
        "ok": True,
        "session_id": session_id,
        "game": game_id,
        "title": GAME_TITLES[game_id],
        "challenge": challenge["public"],
    })

async def api_game_finish(request: web.Request):
    user = get_api_user(request)
    if not user:
        return web.json_response({"ok": False, "error": "Откройте приложение внутри Telegram"}, status=401)
    if not user.get("registered"):
        return web.json_response({"ok": False, "error": "Сначала завершите регистрацию в боте"}, status=403)
    try:
        payload = await request.json()
    except (json.JSONDecodeError, web.HTTPBadRequest):
        return web.json_response({"ok": False, "error": "Неверный запрос"}, status=400)
    if not isinstance(payload, dict):
        return web.json_response({"ok": False, "error": "Неверный запрос"}, status=400)

    session_id = str(payload.get("session_id", ""))[:64]
    answers = payload.get("answers")
    if not session_id or not isinstance(answers, list) or len(answers) > 24:
        return web.json_response({"ok": False, "error": "Некорректный результат раунда"}, status=400)

    uid = int(user["user_id"])
    c = db_conn()
    try:
        c.execute("BEGIN IMMEDIATE")
        session = c.execute(
            "SELECT * FROM miniapp_game_sessions WHERE session_id=? AND user_id=?",
            (session_id, uid),
        ).fetchone()
        if not session:
            c.rollback()
            return web.json_response({"ok": False, "error": "Раунд не найден"}, status=404)
        if session["status"] != "active":
            c.rollback()
            return web.json_response({"ok": False, "error": "Этот раунд уже завершён"}, status=409)
        now = time.time()
        if now - float(session["started_at"]) > 600:
            c.execute("UPDATE miniapp_game_sessions SET status='expired' WHERE session_id=?", (session_id,))
            c.commit()
            return web.json_response({"ok": False, "error": "Время раунда истекло"}, status=410)

        game_id = session["game_id"]
        if game_id not in GAMES or game_id == "pvp_arena":
            c.rollback()
            return web.json_response({"ok": False, "error": "Игра недоступна"}, status=400)
        challenge = json.loads(session["challenge_json"])
        score = max(0, min(100, int(GAMES[game_id].score(challenge, answers))))
        success = score > 0
        claim_date = datetime.now(timezone.utc).date().isoformat()
        points_awarded = 0
        xp_awarded = 0
        won_today = False
        item = None

        if success:
            reward_key = f"game_{game_id}"
            claim = c.execute(
                "INSERT OR IGNORE INTO miniapp_daily_claims(user_id,claim_key,claim_date,points) VALUES(?,?,?,?)",
                (uid, reward_key, claim_date, 0),
            )
            if claim.rowcount:
                won_today = True
                points_awarded = {"spin": 10, "lucky_wheel": 0}.get(game_id, 5)
                xp_awarded = 10
                c.execute(
                    "UPDATE miniapp_daily_claims SET points=? WHERE user_id=? AND claim_key=? AND claim_date=?",
                    (points_awarded, uid, reward_key, claim_date),
                )
                reward = challenge.get("reward")
                if reward and isinstance(reward, dict):
                    cursor = c.execute(
                        "INSERT OR IGNORE INTO miniapp_inventory(user_id,item_id,item_name) VALUES(?,?,?)",
                        (uid, str(reward.get("id", ""))[:64], str(reward.get("name", ""))[:80]),
                    )
                    if cursor.rowcount:
                        item = {"id": reward["id"], "name": reward["name"]}

        c.execute(
            "UPDATE users SET points=COALESCE(points,0)+?, xp=COALESCE(xp,0)+?, wins=COALESCE(wins,0)+? "
            "WHERE user_id=?",
            (points_awarded, xp_awarded, int(won_today), uid),
        )
        c.execute(
            "INSERT INTO miniapp_game_stats(user_id,game_id,plays,best_score,wins) VALUES(?,?,1,?,?) "
            "ON CONFLICT(user_id,game_id) DO UPDATE SET "
            "plays=plays+1,best_score=MAX(best_score,excluded.best_score),wins=wins+excluded.wins",
            (uid, game_id, score, int(won_today)),
        )
        title = f"{GAME_TITLES[game_id]} — раунд {'пройден' if success else 'не пройден'}"
        c.execute(
            "INSERT INTO miniapp_activity(user_id,kind,title,points_delta) VALUES(?,?,?,?)",
            (uid, "arcade", title, points_awarded),
        )
        c.execute(
            "UPDATE miniapp_game_sessions SET status='complete',completed_at=?,score=?,"
            "points_awarded=?,xp_awarded=? WHERE session_id=?",
            (now, score, points_awarded, xp_awarded, session_id),
        )
        totals = c.execute(
            "SELECT points,xp,wins FROM users WHERE user_id=?",
            (uid,),
        ).fetchone()
        c.commit()
        return web.json_response({
            "ok": True,
            "score": score,
            "success": success,
            "rewarded_today": won_today,
            "points_awarded": points_awarded,
            "xp_awarded": xp_awarded,
            "points": int(totals["points"]),
            "xp": int(totals["xp"]),
            "level": int(totals["xp"]) // 100 + 1,
            "wins": int(totals["wins"]),
            "item": item,
            "message": title if won_today else (
                "Раунд пройден. Ежедневная награда за эту игру уже получена."
                if success else title
            ),
        })
    except (ValueError, TypeError, json.JSONDecodeError):
        c.rollback()
        return web.json_response({"ok": False, "error": "Не удалось проверить результат"}, status=400)
    finally:
        c.close()

def _pvp_public_state(c, user_id: int, match):
    player_a = int(match["player_a"])
    is_player_a = player_a == user_id
    opponent_id = int(match["player_b"] if is_player_a else match["player_a"])
    opponent = c.execute("SELECT username FROM users WHERE user_id=?", (opponent_id,)).fetchone()
    own_score = match["score_a"] if is_player_a else match["score_b"]
    opponent_score = match["score_b"] if is_player_a else match["score_a"]
    state = {
        "status": match["status"],
        "match_id": match["match_id"],
        "opponent": opponent["username"] if opponent and opponent["username"] else "Игрок",
        "submitted": own_score is not None,
        "opponent_submitted": opponent_score is not None,
        "score": own_score,
        "opponent_score": opponent_score,
    }
    if match["status"] == "playing":
        state["challenge"] = json.loads(match["challenge_json"])["public"]
    elif match["status"] == "complete":
        winner_id = match["winner_id"]
        state["winner"] = "draw" if winner_id is None else ("you" if int(winner_id) == user_id else "opponent")
    return state

async def api_pvp_join(request: web.Request):
    user = get_api_user(request)
    if not user:
        return web.json_response({"ok": False, "error": "Откройте приложение внутри Telegram"}, status=401)
    if not user.get("registered"):
        return web.json_response({"ok": False, "error": "Сначала завершите регистрацию в боте"}, status=403)

    uid = int(user["user_id"])
    now = time.time()
    c = db_conn()
    try:
        c.execute("BEGIN IMMEDIATE")
        c.execute("DELETE FROM pvp_queue WHERE joined_at<?", (now - 600,))
        c.execute(
            "UPDATE pvp_matches SET status='expired',completed_at=? "
            "WHERE status='playing' AND created_at<?",
            (now, now - 180),
        )
        active = c.execute(
            "SELECT * FROM pvp_matches WHERE status='playing' AND (player_a=? OR player_b=?) "
            "ORDER BY created_at DESC LIMIT 1",
            (uid, uid),
        ).fetchone()
        if active:
            result = _pvp_public_state(c, uid, active)
            c.commit()
            return web.json_response({"ok": True, **result})

        opponent = c.execute(
            "SELECT q.user_id FROM pvp_queue q WHERE q.user_id!=? AND NOT EXISTS("
            "SELECT 1 FROM pvp_matches m WHERE m.status='playing' "
            "AND (m.player_a=q.user_id OR m.player_b=q.user_id)) "
            "ORDER BY q.joined_at LIMIT 1",
            (uid,),
        ).fetchone()
        if not opponent:
            c.execute("INSERT OR REPLACE INTO pvp_queue(user_id,joined_at) VALUES(?,?)", (uid, now))
            c.commit()
            return web.json_response({"ok": True, "status": "waiting"})

        opponent_id = int(opponent["user_id"])
        challenge = GAMES["pvp_arena"].create(random.SystemRandom(), _utc_day_index())
        match_id = uuid.uuid4().hex
        player_a, player_b = sorted((uid, opponent_id))
        c.execute(
            "INSERT INTO pvp_matches(match_id,player_a,player_b,challenge_json,created_at) VALUES(?,?,?,?,?)",
            (match_id, player_a, player_b, json.dumps(challenge, ensure_ascii=False), now),
        )
        c.execute("DELETE FROM pvp_queue WHERE user_id IN (?,?)", (uid, opponent_id))
        match = c.execute("SELECT * FROM pvp_matches WHERE match_id=?", (match_id,)).fetchone()
        result = _pvp_public_state(c, uid, match)
        c.commit()
        return web.json_response({"ok": True, **result})
    finally:
        c.close()

async def api_pvp_status(request: web.Request):
    user = get_api_user(request)
    if not user:
        return web.json_response({"ok": False, "error": "Откройте приложение внутри Telegram"}, status=401)
    uid = int(user["user_id"])
    now = time.time()
    c = db_conn()
    try:
        c.execute(
            "UPDATE pvp_matches SET status='expired',completed_at=? "
            "WHERE status='playing' AND created_at<?",
            (now, now - 180),
        )
        match = c.execute(
            "SELECT * FROM pvp_matches WHERE player_a=? OR player_b=? "
            "ORDER BY created_at DESC LIMIT 1",
            (uid, uid),
        ).fetchone()
        if match and (match["status"] in {"playing", "complete", "expired"}):
            return web.json_response({"ok": True, **_pvp_public_state(c, uid, match)})
        queued = c.execute("SELECT 1 FROM pvp_queue WHERE user_id=?", (uid,)).fetchone()
        return web.json_response({"ok": True, "status": "waiting" if queued else "idle"})
    finally:
        c.close()

async def api_pvp_cancel(request: web.Request):
    user = get_api_user(request)
    if not user:
        return web.json_response({"ok": False, "error": "Откройте приложение внутри Telegram"}, status=401)
    c = db_conn()
    c.execute("DELETE FROM pvp_queue WHERE user_id=?", (int(user["user_id"]),))
    c.commit()
    c.close()
    return web.json_response({"ok": True, "status": "idle"})

async def api_pvp_finish(request: web.Request):
    user = get_api_user(request)
    if not user:
        return web.json_response({"ok": False, "error": "Откройте приложение внутри Telegram"}, status=401)
    if not user.get("registered"):
        return web.json_response({"ok": False, "error": "Сначала завершите регистрацию в боте"}, status=403)
    try:
        payload = await request.json()
    except (json.JSONDecodeError, web.HTTPBadRequest):
        return web.json_response({"ok": False, "error": "Неверный запрос"}, status=400)
    if not isinstance(payload, dict) or not isinstance(payload.get("answers"), list):
        return web.json_response({"ok": False, "error": "Некорректный результат"}, status=400)

    uid = int(user["user_id"])
    match_id = str(payload.get("match_id", ""))[:64]
    answers = payload["answers"]
    if not match_id or len(answers) > 24:
        return web.json_response({"ok": False, "error": "Некорректный результат"}, status=400)
    c = db_conn()
    try:
        c.execute("BEGIN IMMEDIATE")
        match = c.execute(
            "SELECT * FROM pvp_matches WHERE match_id=? AND (player_a=? OR player_b=?)",
            (match_id, uid, uid),
        ).fetchone()
        if not match:
            c.rollback()
            return web.json_response({"ok": False, "error": "Матч не найден"}, status=404)
        if match["status"] != "playing":
            c.rollback()
            return web.json_response({"ok": False, "error": "Матч уже завершён"}, status=409)

        is_player_a = int(match["player_a"]) == uid
        own_column = "score_a" if is_player_a else "score_b"
        if match[own_column] is not None:
            c.rollback()
            return web.json_response({"ok": False, "error": "Результат уже отправлен"}, status=409)
        challenge = json.loads(match["challenge_json"])
        score = GAMES["pvp_arena"].score(challenge, answers)
        submitted_column = "submitted_at_a" if is_player_a else "submitted_at_b"
        c.execute(
            f"UPDATE pvp_matches SET {own_column}=?,{submitted_column}=? WHERE match_id=?",
            (score, time.time(), match_id),
        )
        updated = c.execute("SELECT * FROM pvp_matches WHERE match_id=?", (match_id,)).fetchone()
        if updated["score_a"] is None or updated["score_b"] is None:
            c.commit()
            return web.json_response({
                "ok": True,
                "status": "waiting_opponent",
                "score": score,
                "message": "Результат принят. Ждём соперника.",
            })

        score_a = int(updated["score_a"])
        score_b = int(updated["score_b"])
        if score_a != score_b:
            winner_id = int(updated["player_a"]) if score_a > score_b else int(updated["player_b"])
        else:
            submitted_a = float(updated["submitted_at_a"])
            submitted_b = float(updated["submitted_at_b"])
            winner_id = int(updated["player_a"]) if submitted_a < submitted_b else (
                int(updated["player_b"]) if submitted_b < submitted_a else None
            )
        now = time.time()
        c.execute(
            "UPDATE pvp_matches SET status='complete',winner_id=?,completed_at=? WHERE match_id=?",
            (winner_id, now, match_id),
        )
        claim_date = datetime.now(timezone.utc).date().isoformat()
        players = (
            (int(updated["player_a"]), score_a),
            (int(updated["player_b"]), score_b),
        )
        for player_id, player_score in players:
            points_awarded = 0
            xp_awarded = 0
            participation = c.execute(
                "INSERT OR IGNORE INTO miniapp_daily_claims(user_id,claim_key,claim_date,points) "
                "VALUES(?,?,?,?)",
                (player_id, "pvp_participation", claim_date, 3),
            )
            if participation.rowcount:
                points_awarded += 3
                xp_awarded += 5
            player_won = winner_id == player_id
            if player_won:
                victory = c.execute(
                    "INSERT OR IGNORE INTO miniapp_daily_claims(user_id,claim_key,claim_date,points) "
                    "VALUES(?,?,?,?)",
                    (player_id, "pvp_victory", claim_date, 5),
                )
                if victory.rowcount:
                    points_awarded += 5
                    xp_awarded += 10
                    c.execute("UPDATE users SET wins=COALESCE(wins,0)+1 WHERE user_id=?", (player_id,))
            c.execute(
                "UPDATE users SET points=COALESCE(points,0)+?,xp=COALESCE(xp,0)+? WHERE user_id=?",
                (points_awarded, xp_awarded, player_id),
            )
            c.execute(
                "INSERT INTO miniapp_game_stats(user_id,game_id,plays,best_score,wins) VALUES(?, 'pvp_arena',1,?,?) "
                "ON CONFLICT(user_id,game_id) DO UPDATE SET "
                "plays=plays+1,best_score=MAX(best_score,excluded.best_score),wins=wins+excluded.wins",
                (player_id, player_score, int(player_won and victory.rowcount)),
            )
            outcome = "ничья" if winner_id is None else ("победа" if player_won else "матч завершён")
            c.execute(
                "INSERT INTO miniapp_activity(user_id,kind,title,points_delta) VALUES(?,?,?,?)",
                (player_id, "pvp", f"PvP Arena — {outcome}", points_awarded),
            )
        final_match = c.execute("SELECT * FROM pvp_matches WHERE match_id=?", (match_id,)).fetchone()
        result = _pvp_public_state(c, uid, final_match)
        c.commit()
        return web.json_response({"ok": True, **result})
    except (ValueError, TypeError, json.JSONDecodeError):
        c.rollback()
        return web.json_response({"ok": False, "error": "Не удалось проверить результат"}, status=400)
    finally:
        c.close()

@router.pre_checkout_query()
async def stars_pre_checkout(query: PreCheckoutQuery):
    await query.answer(ok=False, error_message="Платежи в LewinShop отключены")

@router.message(F.successful_payment)
async def stars_payment_success(msg: Message):
    payment = msg.successful_payment
    try:
        await msg.bot.refund_star_payment(
            user_id=msg.from_user.id,
            telegram_payment_charge_id=payment.telegram_payment_charge_id,
        )
    except Exception:
        logging.exception("Could not refund a legacy LewinShop Stars payment for user %s", msg.from_user.id)
        await msg.answer("Платежи отключены. Не удалось автоматически оформить возврат — обратитесь к администратору.")
        return
    await msg.answer("Платежи в LewinShop отключены; Telegram Stars возвращены.")

# =====================================================================
# 11. ЗАПУСК
# =====================================================================

# =====================================================================
# PLATFORM HANDLERS
# =====================================================================

class SupportCreate(StatesGroup):
    waiting_text = State()

class SupportChat(StatesGroup):
    waiting_operator_name = State()
    chatting = State()  # operator replies
    user_reply = State()  # user replies

class SupportRate(StatesGroup):
    waiting_rating = State()

class AdminRoleManage(StatesGroup):
    user_query = State()
    role = State()

class AdminBalance(StatesGroup):
    user_query = State()
    amount = State()
    reason = State()

class AdminProb(StatesGroup):
    game_key = State()
    value = State()

class AdminPromoFSM(StatesGroup):
    code = State()
    amount = State()
    max_uses = State()
    per_user = State()
    expires = State()

class AdminVacancyFSM(StatesGroup):
    title = State()
    description = State()
    salary = State()
    requirements = State()
    edit_id = State()
    edit_field = State()
    edit_value = State()

class AdminTaskFSM(StatesGroup):
    title = State()
    description = State()
    reward = State()
    channel = State()
    edit_id = State()
    edit_field = State()
    edit_value = State()

class AdminGiveawayFSM(StatesGroup):
    title = State()
    description = State()
    prize = State()
    winners = State()
    ends = State()

class VacancyApplyFSM(StatesGroup):
    chatting_owner = State()
    chatting_user = State()

# in-memory chat bindings
SUPPORT_ACTIVE = {}   # operator_id -> ticket_id
USER_SUPPORT_ACTIVE = {}  # user_id -> ticket_id
VACANCY_ACTIVE_OWNER = {} # owner_id -> application_id
VACANCY_ACTIVE_USER = {}  # user_id -> application_id
PENDING_RATING = {}  # user_id -> ticket_id

# ---------- user menu entry points ----------

@router.message(F.text == "🎧 Техподдержка")
async def support_entry_msg(msg: Message, state: FSMContext):
    await state.clear()
    await msg.answer("🎧 <b>Техническая поддержка</b>\n\nВыберите действие:", reply_markup=support_user_kb())

@router.callback_query(F.data == "support_menu")
async def support_entry_cb(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_edit(cq, "🎧 <b>Техническая поддержка</b>\n\nВыберите действие:", reply_markup=support_user_kb())
    await cq.answer()

@router.callback_query(F.data == "support_create")
async def support_create(cq: CallbackQuery, state: FSMContext):
    await state.set_state(SupportCreate.waiting_text)
    await safe_edit(cq, "📝 Опишите вашу проблему одним сообщением.\n\nМожно прикрепить фото вместе с текстом.", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ Отмена", callback_data="support_menu")]]))
    await cq.answer()

@router.message(SupportCreate.waiting_text)
async def support_create_receive(msg: Message, state: FSMContext):
    text = msg.caption or msg.text or ""
    if not text.strip() and not msg.photo:
        await msg.answer("Пожалуйста, отправьте текст или фото с описанием проблемы.")
        return
    if msg.photo and not text.strip():
        text = "(фото без текста)"
    uid = msg.from_user.id
    uname = ("@" + msg.from_user.username) if msg.from_user.username else "нет"
    tid = db_create_ticket(uid, uname, text.strip())
    if msg.photo:
        db_add_ticket_message(tid, "user", uid, uname, "photo", text.strip(), msg.photo[-1].file_id)
    else:
        db_add_ticket_message(tid, "user", uid, uname, "text", text.strip(), None)
    await state.clear()
    await msg.answer(f"✅ Обращение <b>#{tid}</b> создано.\nОжидайте подключения оператора.", reply_markup=support_user_kb())

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Принять", callback_data=f"st_accept:{tid}"), InlineKeyboardButton(text="❌ Отклонить", callback_data=f"st_decline:{tid}")],
    ])
    notify = (f"🎧 <b>Новое обращение #{tid}</b>\n\n"
              f"👤 Имя: <b>{msg.from_user.full_name}</b>\n"
              f"🔗 Username: {uname}\n"
              f"🆔 Telegram ID: <code>{uid}</code>\n"
              f"🕒 Дата: <b>{time.strftime('%Y-%m-%d %H:%M:%S')}</b>\n\n"
              f"💬 Текст:\n{text.strip()}")
    for sid in get_owner_ids():
        try:
            if msg.photo:
                await msg.bot.send_photo(sid, msg.photo[-1].file_id, caption=notify, reply_markup=kb)
            else:
                await msg.bot.send_message(sid, notify, reply_markup=kb)
        except Exception:
            pass
    # notify support/moderators too
    c = db_conn(); staff = c.execute("SELECT user_id FROM users WHERE role IN ('support','moderator')").fetchall(); c.close()
    for s in staff:
        sid = int(s["user_id"])
        if sid in get_owner_ids(): continue
        try:
            if msg.photo:
                await msg.bot.send_photo(sid, msg.photo[-1].file_id, caption=notify, reply_markup=kb)
            else:
                await msg.bot.send_message(sid, notify, reply_markup=kb)
        except Exception:
            pass

@router.callback_query(F.data == "support_my")
async def support_my(cq: CallbackQuery):
    c = db_conn(); rows = c.execute("SELECT id,status,created_at FROM support_tickets WHERE user_id=? ORDER BY id DESC LIMIT 10", (cq.from_user.id,)).fetchall(); c.close()
    if not rows:
        await safe_edit(cq, "У вас пока нет обращений.", reply_markup=support_user_kb()); await cq.answer(); return
    lines = ["📨 <b>Мои обращения</b>\n"]
    for r in rows:
        lines.append(f"• #{r['id']} — {TICKET_STATUS_LABEL.get(r['status'], r['status'])} ({r['created_at']})")
    await safe_edit(cq, "\n".join(lines), reply_markup=support_user_kb())
    await cq.answer()

@router.callback_query(F.data.startswith("st_decline:"))
async def st_decline(cq: CallbackQuery):
    if not can_manage_support(cq.from_user.id):
        await cq.answer("Нет доступа", show_alert=True); return
    tid = int(cq.data.split(":")[1])
    t = db_get_ticket(tid)
    if not t or t["status"] != "open":
        await cq.answer("Обращение уже обработано", show_alert=True); return
    db_set_ticket_status(tid, "declined", cq.from_user.id, cq.from_user.full_name)
    await cq.message.edit_reply_markup(reply_markup=None)
    await cq.message.answer(f"❌ Обращение #{tid} отклонено.")
    try:
        await cq.bot.send_message(t["user_id"], f"❌ Ваше обращение #{tid} отклонено. Если проблема актуальна — создайте новое обращение.", reply_markup=support_user_kb())
    except Exception:
        pass
    await cq.answer("Отклонено")

@router.callback_query(F.data.startswith("st_accept:"))
async def st_accept(cq: CallbackQuery, state: FSMContext):
    if not can_manage_support(cq.from_user.id):
        await cq.answer("Нет доступа", show_alert=True); return
    tid = int(cq.data.split(":")[1])
    t = db_get_ticket(tid)
    if not t or t["status"] not in ("open",):
        await cq.answer("Обращение уже обработано", show_alert=True); return
    # reserve ticket
    db_set_ticket_status(tid, "accepted", cq.from_user.id, "Оператор")
    await state.set_state(SupportChat.waiting_operator_name)
    await state.update_data(ticket_id=tid)
    SUPPORT_ACTIVE[cq.from_user.id] = tid
    await cq.message.edit_reply_markup(reply_markup=None)
    await cq.message.answer(f"✅ Вы приняли обращение #{tid}.\nВведите имя оператора (как показать пользователю):")
    await cq.answer()

@router.message(SupportChat.waiting_operator_name)
async def support_operator_name(msg: Message, state: FSMContext):
    data = await state.get_data()
    tid = data.get("ticket_id") or SUPPORT_ACTIVE.get(msg.from_user.id)
    if not tid:
        await state.clear(); await msg.answer("Активное обращение не найдено."); return
    name = (msg.text or "").strip()[:60]
    if not name:
        await msg.answer("Введите имя оператора текстом."); return
    t = db_get_ticket(tid)
    if not t:
        await state.clear(); await msg.answer("Тикет не найден."); return
    db_set_ticket_status(tid, "accepted", msg.from_user.id, name)
    await state.set_state(SupportChat.chatting)
    await state.update_data(ticket_id=tid, operator_name=name)
    SUPPORT_ACTIVE[msg.from_user.id] = tid
    USER_SUPPORT_ACTIVE[int(t["user_id"])] = tid
    await msg.answer(
        f"👤 Вы подключены к обращению #{tid} как <b>{name}</b>.\n\n"
        f"Пишите сообщения сюда — они будут уходить пользователю.\n"
        f"Команды:\n/close_ticket — закрыть обращение\n/transfer_ticket — передать другому сотруднику",
    )
    try:
        await msg.bot.send_message(int(t["user_id"]), f"✅ К вашему обращению #{tid} подключился оператор <b>{name}</b>.\nНапишите ваше сообщение, и мы обязательно вам поможем.")
    except Exception:
        pass

@router.message(Command("close_ticket"))
async def support_close_cmd(msg: Message, state: FSMContext):
    tid = SUPPORT_ACTIVE.get(msg.from_user.id)
    if not tid:
        # maybe owner closing by reply-less context not tracked; ignore
        return
    await _close_ticket(msg.bot, tid, msg.from_user.id, state)

async def _close_ticket(bot: Bot, tid: int, by_uid: int, operator_state: FSMContext | None = None):
    t = db_get_ticket(tid)
    if not t or t["status"] == "closed":
        return
    db_set_ticket_status(tid, "closed", t["operator_id"], t["operator_name"])
    # clear bindings
    op_id = t["operator_id"]
    if op_id and SUPPORT_ACTIVE.get(int(op_id)) == tid:
        SUPPORT_ACTIVE.pop(int(op_id), None)
    if USER_SUPPORT_ACTIVE.get(int(t["user_id"])) == tid:
        USER_SUPPORT_ACTIVE.pop(int(t["user_id"]), None)
    if operator_state:
        await operator_state.clear()
    try:
        await bot.send_message(int(t["user_id"]),
            "✅ Ваше обращение закрыто.\nПожалуйста, оцените качество нашей технической поддержки от 1 до 5.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=str(i), callback_data=f"st_rate:{tid}:{i}") for i in range(1,6)]]))
    except Exception:
        pass
    if op_id:
        try:
            await bot.send_message(int(op_id), f"Обращение #{tid} закрыто.")
        except Exception:
            pass

@router.callback_query(F.data.startswith("st_rate:"))
async def st_rate(cq: CallbackQuery):
    parts = cq.data.split(":")
    tid = int(parts[1]); rating = int(parts[2])
    t = db_get_ticket(tid)
    if not t or int(t["user_id"]) != cq.from_user.id:
        await cq.answer("Это не ваше обращение", show_alert=True); return
    if db_get_ticket_rating(tid):
        await cq.answer("Вы уже оценили это обращение", show_alert=True); return
    if rating < 1 or rating > 5:
        await cq.answer("Оценка от 1 до 5", show_alert=True); return
    db_set_ticket_rating(tid, cq.from_user.id, t["operator_id"], t["operator_name"], rating)
    await cq.message.edit_text(f"Спасибо! Ваша оценка: {'⭐'*rating} ({rating}/5)")
    # notify owner
    for oid in get_owner_ids():
        try:
            await cq.bot.send_message(oid, f"⭐ Оценка по обращению #{tid}: {rating}/5\nОператор: {t['operator_name'] or '—'}")
        except Exception:
            pass
    await cq.answer("Спасибо за оценку!")

@router.message(Command("transfer_ticket"))
async def support_transfer_cmd(msg: Message, state: FSMContext):
    tid = SUPPORT_ACTIVE.get(msg.from_user.id)
    if not tid:
        return
    t = db_get_ticket(tid)
    if not t or t["status"] != "accepted":
        await msg.answer("Активное обращение не найдено."); return
    # show staff list
    c = db_conn(); staff = c.execute("SELECT user_id, username, role FROM users WHERE role IN ('support','moderator','owner') AND user_id!=?", (msg.from_user.id,)).fetchall(); c.close()
    if not staff:
        await msg.answer("Нет других сотрудников для передачи."); return
    rows=[]
    for s in staff[:20]:
        name = f"@{s['username']}" if s['username'] else str(s['user_id'])
        rows.append([InlineKeyboardButton(text=f"{name} ({s['role']})", callback_data=f"st_transfer:{tid}:{s['user_id']}")])
    rows.append([InlineKeyboardButton(text="Отмена", callback_data="noop")])
    await msg.answer("Кому передать обращение?", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))

@router.callback_query(F.data.startswith("st_transfer:"))
async def st_transfer(cq: CallbackQuery, state: FSMContext):
    parts=cq.data.split(":")
    tid=int(parts[1]); target=int(parts[2])
    t=db_get_ticket(tid)
    if not t or t["status"]!="accepted":
        await cq.answer("Тикет недоступен", show_alert=True); return
    if not can_manage_support(target):
        await cq.answer("Этот пользователь не сотрудник поддержки", show_alert=True); return
    old_op = t["operator_id"]
    db_set_ticket_status(tid, "open", None, None) # back to open for target to accept
    if old_op and SUPPORT_ACTIVE.get(int(old_op)) == tid:
        SUPPORT_ACTIVE.pop(int(old_op), None)
    await cq.message.edit_text(f"Обращение #{tid} передано другому сотруднику. Ему нужно нажать «Принять».")
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="✅ Принять", callback_data=f"st_accept:{tid}"), InlineKeyboardButton(text="❌ Отклонить", callback_data=f"st_decline:{tid}")]])
    try:
        await cq.bot.send_message(target, f"📩 Вам передано обращение #{tid}.\n\nПользователь: {t['username'] or t['telegram_id']}\nТекст: {t['text']}", reply_markup=kb)
    except Exception:
        pass
    try:
        await cq.bot.send_message(int(t["user_id"]), "🔁 Ваше обращение передаётся другому оператору, пожалуйста, ожидайте.")
    except Exception:
        pass
    await cq.answer()

# Two-way support chat routing
@router.message(SupportChat.chatting)
async def support_operator_message(msg: Message, state: FSMContext):
    tid = SUPPORT_ACTIVE.get(msg.from_user.id)
    if not tid:
        await state.clear(); return
    t = db_get_ticket(tid)
    if not t or t["status"] != "accepted":
        SUPPORT_ACTIVE.pop(msg.from_user.id, None)
        await state.clear()
        await msg.answer("Это обращение уже не активно.")
        return
    # forward to user
    op_name = t["operator_name"] or "Оператор"
    try:
        if msg.photo:
            caption = msg.caption or ""
            await msg.bot.send_photo(int(t["user_id"]), msg.photo[-1].file_id, caption=f"💬 <b>{op_name}:</b>\n{caption}" if caption else f"💬 <b>{op_name}</b> отправил фото")
            db_add_ticket_message(tid, "operator", msg.from_user.id, op_name, "photo", caption, msg.photo[-1].file_id)
        else:
            text = msg.text or ""
            await msg.bot.send_message(int(t["user_id"]), f"💬 <b>{op_name}:</b>\n{text}")
            db_add_ticket_message(tid, "operator", msg.from_user.id, op_name, "text", text, None)
        await msg.answer("✅ Отправлено.")
    except Exception as e:
        await msg.answer(f"Не удалось доставить сообщение: {e}")

@router.message(F.text, lambda m: USER_SUPPORT_ACTIVE.get(m.from_user.id) is not None)
async def support_user_message(msg: Message):
    tid = USER_SUPPORT_ACTIVE.get(msg.from_user.id)
    if not tid:
        return
    t = db_get_ticket(tid)
    if not t or t["status"] != "accepted" or not t["operator_id"]:
        USER_SUPPORT_ACTIVE.pop(msg.from_user.id, None)
        return
    op_id = int(t["operator_id"])
    text = msg.text or msg.caption or ""
    try:
        if msg.photo:
            await msg.bot.send_photo(op_id, msg.photo[-1].file_id, caption=f"📩 Сообщение от пользователя #{tid} ({t['username'] or t['user_id']}):\n{text}")
            db_add_ticket_message(tid, "user", msg.from_user.id, t["username"], "photo", text, msg.photo[-1].file_id)
        else:
            await msg.bot.send_message(op_id, f"📩 Сообщение от пользователя #{tid} ({t['username'] or t['user_id']}):\n{text}")
            db_add_ticket_message(tid, "user", msg.from_user.id, t["username"], "text", text, None)
    except Exception:
        pass

@router.message(F.photo, lambda m: USER_SUPPORT_ACTIVE.get(m.from_user.id) is not None)
async def support_user_photo(msg: Message):
    # delegate to same logic
    await support_user_message(msg)

# Also route operator photos when in chatting state (handler above catches text only)
@router.message(SupportChat.chatting, F.photo)
async def support_operator_photo(msg: Message, state: FSMContext):
    await support_operator_message(msg, state)



# ---------- Vacancies (user) ----------
@router.message(F.text == "💼 Вакансии")
async def vacancies_msg(msg: Message):
    await vacancies_show(msg.from_user.id, msg)

async def vacancies_show(uid:int, msg:Message=None, cq:CallbackQuery=None):
    vacs = db_vacancy_list(active_only=True)
    text_out = "💼 <b>Вакансии</b>\n\n"
    rows=[]
    if not vacs:
        text_out += "Сейчас открытых вакансий нет."
    else:
        text_out += "Выберите вакансию:"
        for v in vacs[:30]:
            rows.append([InlineKeyboardButton(text=f"💼 {v['title']}", callback_data=f"vac_view:{v['id']}")])
    rows.append([InlineKeyboardButton(text="⬅️ В меню", callback_data="back_menu")])
    kb=InlineKeyboardMarkup(inline_keyboard=rows)
    if cq:
        await safe_edit(cq, text_out, reply_markup=kb)
    else:
        await msg.answer(text_out, reply_markup=kb)

@router.callback_query(F.data == "vacancies_menu")
async def vacancies_cb(cq: CallbackQuery):
    await vacancies_show(cq.from_user.id, cq=cq)
    await cq.answer()

@router.callback_query(F.data.startswith("vac_view:"))
async def vac_view(cq: CallbackQuery):
    vid=int(cq.data.split(":")[1]); v=db_vacancy_get(vid)
    if not v or not int(v['is_active']):
        await cq.answer("Вакансия недоступна", show_alert=True); return
    text_out = (f"💼 <b>{v['title']}</b>\n\n"
                f"📝 <b>Описание:</b>\n{v['description']}\n\n"
                f"💰 <b>Зарплата:</b> {v['salary']}\n\n"
                f"📌 <b>Требования:</b>\n{v['requirements'] or '—'}")
    kb=InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Пройти собеседование", callback_data=f"vac_apply:{vid}")],
        [InlineKeyboardButton(text="⬅️ К вакансиям", callback_data="vacancies_menu")],
    ])
    await safe_edit(cq, text_out, reply_markup=kb); await cq.answer()

@router.callback_query(F.data.startswith("vac_apply:"))
async def vac_apply(cq: CallbackQuery):
    vid=int(cq.data.split(":")[1]); v=db_vacancy_get(vid)
    if not v or not int(v['is_active']):
        await cq.answer("Вакансия недоступна", show_alert=True); return
    uid=cq.from_user.id
    uname = ("@"+cq.from_user.username) if cq.from_user.username else "нет"
    aid = db_vacancy_apply(vid, v['title'], uid, uname, uid)
    await safe_edit(cq, f"✅ Заявка на вакансию <b>{v['title']}</b> отправлена владельцу.\nНомер заявки: #{aid}", reply_markup=back_to_main_kb())
    kb=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="✅ Принять", callback_data=f"vapp_accept:{aid}"), InlineKeyboardButton(text="❌ Отклонить", callback_data=f"vapp_decline:{aid}")]])
    notify=(f"💼 <b>Заявка на собеседование #{aid}</b>\n\n"
            f"Вакансия: <b>{v['title']}</b>\n"
            f"Имя: <b>{cq.from_user.full_name}</b>\n"
            f"Username: {uname}\n"
            f"Telegram ID: <code>{uid}</code>\n"
            f"Дата: <b>{time.strftime('%Y-%m-%d %H:%M:%S')}</b>")
    for oid in get_owner_ids():
        try: await cq.bot.send_message(oid, notify, reply_markup=kb)
        except Exception: pass
    await cq.answer("Заявка отправлена")

@router.callback_query(F.data.startswith("vapp_decline:"))
async def vapp_decline(cq: CallbackQuery):
    if not is_owner(cq.from_user.id):
        await cq.answer("Нет доступа", show_alert=True); return
    aid=int(cq.data.split(":")[1]); a=db_vacancy_app_get(aid)
    if not a or a['status']!='pending':
        await cq.answer("Заявка уже обработана", show_alert=True); return
    db_vacancy_app_set_status(aid,'declined',cq.from_user.id)
    await cq.message.edit_reply_markup(reply_markup=None)
    await cq.message.answer(f"❌ Заявка #{aid} отклонена.")
    try: await cq.bot.send_message(int(a['user_id']), f"❌ Ваша заявка на вакансию «{a['vacancy_title']}» отклонена.")
    except Exception: pass
    await cq.answer()

@router.callback_query(F.data.startswith("vapp_accept:"))
async def vapp_accept(cq: CallbackQuery, state: FSMContext):
    if not is_owner(cq.from_user.id):
        await cq.answer("Нет доступа", show_alert=True); return
    aid=int(cq.data.split(":")[1]); a=db_vacancy_app_get(aid)
    if not a or a['status']!='pending':
        await cq.answer("Заявка уже обработана", show_alert=True); return
    db_vacancy_app_set_status(aid,'accepted',cq.from_user.id)
    VACANCY_ACTIVE_OWNER[cq.from_user.id]=aid
    VACANCY_ACTIVE_USER[int(a['user_id'])]=aid
    await state.set_state(VacancyApplyFSM.chatting_owner)
    await state.update_data(app_id=aid)
    await cq.message.edit_reply_markup(reply_markup=None)
    await cq.message.answer(f"✅ Вы приняли заявку #{aid} по вакансии «{a['vacancy_title']}».\nНапишите сообщение кандидату. /close_vacancy — завершить чат.")
    try: await cq.bot.send_message(int(a['user_id']), f"✅ Ваша заявка на вакансию «{a['vacancy_title']}» принята! Владелец подключился к чату. Напишите сообщение.")
    except Exception: pass
    await cq.answer()

@router.message(Command("close_vacancy"))
async def close_vacancy(msg: Message, state: FSMContext):
    aid = VACANCY_ACTIVE_OWNER.get(msg.from_user.id)
    if not aid: return
    a=db_vacancy_app_get(aid)
    if a:
        db_vacancy_app_set_status(aid,'closed',msg.from_user.id)
        try: await msg.bot.send_message(int(a['user_id']), "Собеседование завершено. Спасибо!")
        except Exception: pass
    VACANCY_ACTIVE_OWNER.pop(msg.from_user.id, None)
    if a: VACANCY_ACTIVE_USER.pop(int(a['user_id']), None)
    await state.clear()
    await msg.answer("Чат по вакансии закрыт.")

@router.message(VacancyApplyFSM.chatting_owner)
async def vacancy_owner_msg(msg: Message, state: FSMContext):
    aid = VACANCY_ACTIVE_OWNER.get(msg.from_user.id)
    if not aid: await state.clear(); return
    a=db_vacancy_app_get(aid)
    if not a or a['status']!='accepted':
        await state.clear(); VACANCY_ACTIVE_OWNER.pop(msg.from_user.id,None); return
    try:
        if msg.photo:
            await msg.bot.send_photo(int(a['user_id']), msg.photo[-1].file_id, caption=f"💼 Владелец: {msg.caption or ''}")
        else:
            await msg.bot.send_message(int(a['user_id']), f"💼 Владелец: {msg.text or ''}")
        await msg.answer("✅ Отправлено.")
    except Exception as e:
        await msg.answer(f"Ошибка доставки: {e}")

@router.message(F.text, lambda m: VACANCY_ACTIVE_USER.get(m.from_user.id) is not None)
async def vacancy_user_msg(msg: Message):
    aid = VACANCY_ACTIVE_USER.get(msg.from_user.id)
    if not aid: return
    a=db_vacancy_app_get(aid)
    if not a or a['status']!='accepted' or not a['owner_id']: return
    try:
        if msg.photo:
            await msg.bot.send_photo(int(a['owner_id']), msg.photo[-1].file_id, caption=f"📩 Кандидат #{aid} ({a['username'] or a['user_id']}): {msg.caption or ''}")
        else:
            await msg.bot.send_message(int(a['owner_id']), f"📩 Кандидат #{aid} ({a['username'] or a['user_id']}): {msg.text or ''}")
    except Exception: pass

@router.message(F.photo, lambda m: VACANCY_ACTIVE_USER.get(m.from_user.id) is not None)
async def vacancy_user_photo(msg: Message):
    await vacancy_user_msg(msg)

# ---------- Tasks (user) ----------
@router.message(F.text == "📋 Задания")
async def tasks_msg(msg: Message):
    await tasks_show(msg, cq=None)

async def tasks_show(msg: Message=None, cq: CallbackQuery=None):
    tasks = db_task_list(active_only=True)
    rows=[]
    text_out = "📋 <b>Задания</b>\n\nВыполняйте задания и получайте награду.\n"
    if not tasks:
        text_out += "\nСейчас заданий нет."
    for t in tasks[:30]:
        mark = "✅" if (cq and db_task_completed(t['id'], cq.from_user.id)) or (msg and db_task_completed(t['id'], msg.from_user.id)) else "🔹"
        rows.append([InlineKeyboardButton(text=f"{mark} {t['title']} (+{t['reward']})", callback_data=f"task_view:{t['id']}")])
    rows.append([InlineKeyboardButton(text="⬅️ В меню", callback_data="back_menu")])
    kb=InlineKeyboardMarkup(inline_keyboard=rows)
    if cq: await safe_edit(cq, text_out, reply_markup=kb)
    else: await msg.answer(text_out, reply_markup=kb)

@router.callback_query(F.data=="tasks_menu")
async def tasks_cb(cq: CallbackQuery):
    await tasks_show(cq=cq); await cq.answer()

@router.callback_query(F.data.startswith("task_view:"))
async def task_view(cq: CallbackQuery):
    tid=int(cq.data.split(":")[1]); t=db_task_get(tid)
    if not t or not int(t['is_active']):
        await cq.answer("Задание недоступно", show_alert=True); return
    done = db_task_completed(tid, cq.from_user.id)
    status = "✅ Выполнено" if done else "⏳ Не выполнено"
    text_out=(f"📋 <b>{t['title']}</b>\n\n{t['description']}\n\n"
              f"🎁 Награда: <b>{t['reward']}</b>\n"
              f"Статус: {status}")
    rows=[]
    if t['channel_url']:
        rows.append([InlineKeyboardButton(text="🔗 Открыть канал", url=t['channel_url'])])
    if not done:
        rows.append([InlineKeyboardButton(text="✅ Проверить выполнение", callback_data=f"task_do:{tid}")])
    rows.append([InlineKeyboardButton(text="⬅️ К заданиям", callback_data="tasks_menu")])
    await safe_edit(cq, text_out, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cq.answer()

@router.callback_query(F.data.startswith("task_do:"))
async def task_do(cq: CallbackQuery):
    tid=int(cq.data.split(":")[1]); t=db_task_get(tid)
    if not t or not int(t['is_active']):
        await cq.answer("Задание недоступно", show_alert=True); return
    uid=cq.from_user.id
    if db_task_completed(tid, uid):
        await cq.answer("Вы уже получили награду за это задание", show_alert=True); return
    # real subscription check
    if t['task_type'] == 'subscribe':
        channel_id = (t['channel_id'] or '').strip()
        if not channel_id:
            await cq.answer("У задания не настроен канал для проверки. Сообщите администратору.", show_alert=True); return
        ok = await check_channel_subscription(cq.bot, uid, channel_id)
        if not ok:
            await cq.answer("Подписка не найдена. Подпишитесь на канал и попробуйте снова.", show_alert=True); return
    # give reward once
    ok = db_task_complete(tid, uid, float(t['reward'] or 0))
    if not ok:
        await cq.answer("Награда уже была выдана ранее.", show_alert=True); return
    reward = float(t['reward'] or 0)
    if reward != 0:
        db_adjust_balance(uid, reward, f"Награда за задание #{tid}")
    await cq.answer("Задание выполнено! Награда начислена.", show_alert=True)
    await task_view(cq)

# ---------- Giveaways (user) ----------
@router.callback_query(F.data=="giveaways_menu")
async def giveaways_menu(cq: CallbackQuery):
    rows=db_giveaway_list(active_only=True)
    text_out="🎁 <b>Розыгрыши</b>\n\n"
    kb_rows=[]
    if not rows:
        text_out+="Сейчас активных розыгрышей нет."
    for g in rows[:20]:
        kb_rows.append([InlineKeyboardButton(text=f"🎁 {g['title']}", callback_data=f"gw_view:{g['id']}")])
    kb_rows.append([InlineKeyboardButton(text="⬅️ В меню", callback_data="back_menu")])
    await safe_edit(cq, text_out, reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_rows))
    await cq.answer()

@router.callback_query(F.data.startswith("gw_view:"))
async def gw_view(cq: CallbackQuery):
    gid=int(cq.data.split(":")[1]); g=db_giveaway_get(gid)
    if not g: await cq.answer("Розыгрыш не найден", show_alert=True); return
    entries=db_giveaway_entries(gid)
    joined = any(int(e['user_id'])==cq.from_user.id for e in entries)
    text_out=(f"🎁 <b>{g['title']}</b>\n\n{g['description']}\n\n"
              f"🏆 Приз: <b>{g['prize']}</b>\n"
              f"👥 Победителей: <b>{g['winners_count']}</b>\n"
              f"📅 Окончание: <b>{g['ends_at'] or '—'}</b>\n"
              f"👤 Участников: <b>{len(entries)}</b>\n"
              f"Статус: <b>{'Активен' if g['status']=='active' else 'Завершён'}</b>")
    rows=[]
    if g['status']=='active' and not joined:
        rows.append([InlineKeyboardButton(text="✅ Участвовать", callback_data=f"gw_join:{gid}")])
    elif joined:
        rows.append([InlineKeyboardButton(text="✅ Вы уже участвуете", callback_data="noop")])
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="giveaways_menu")])
    await safe_edit(cq, text_out, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)); await cq.answer()

@router.callback_query(F.data.startswith("gw_join:"))
async def gw_join(cq: CallbackQuery):
    gid=int(cq.data.split(":")[1]); g=db_giveaway_get(gid)
    if not g or g['status']!='active':
        await cq.answer("Розыгрыш недоступен", show_alert=True); return
    ok=db_giveaway_join(gid, cq.from_user.id, ("@"+cq.from_user.username) if cq.from_user.username else None)
    if ok:
        await cq.answer("Вы участвуете!", show_alert=True)
    else:
        await cq.answer("Вы уже участвуете.", show_alert=True)
    await gw_view(cq)

@router.callback_query(F.data=="noop")
async def noop(cq: CallbackQuery):
    await cq.answer()


# ---------- Support panel ----------
@router.callback_query(F.data=="support_panel")
async def support_panel(cq: CallbackQuery):
    if not can_manage_support(cq.from_user.id):
        await cq.answer("Нет доступа", show_alert=True); return
    rows=[
        [InlineKeyboardButton(text="🟡 Открытые обращения", callback_data="adm_support_open")],
        [InlineKeyboardButton(text="🟢 Мои активные", callback_data="adm_support_mine")],
        [InlineKeyboardButton(text="📊 Статистика поддержки", callback_data="adm_support_stats")],
        [InlineKeyboardButton(text="⬅️ В меню", callback_data="back_menu")],
    ]
    await safe_edit(cq, "🎧 <b>Панель поддержки</b>", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cq.answer()

@router.callback_query(F.data=="adm_support")
async def adm_support(cq: CallbackQuery):
    if not can_manage_support(cq.from_user.id):
        await cq.answer("Нет доступа", show_alert=True); return
    rows=[
        [InlineKeyboardButton(text="🟡 Открытые обращения", callback_data="adm_support_open")],
        [InlineKeyboardButton(text="🟢 В работе", callback_data="adm_support_active")],
        [InlineKeyboardButton(text="⚪ Закрытые", callback_data="adm_support_closed")],
        [InlineKeyboardButton(text="📊 Статистика/оценки", callback_data="adm_support_stats")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_admin")],
    ]
    await safe_edit(cq, "🎧 <b>Техническая поддержка</b>", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cq.answer()

async def _show_tickets(cq: CallbackQuery, status=None, operator_id=None, title="Обращения"):
    tickets = db_list_tickets(status=status, limit=15, operator_id=operator_id)
    lines=[f"🎧 <b>{title}</b>\n"]
    rows=[]
    if not tickets:
        lines.append("Обращений нет.")
    for t in tickets:
        uname=t['username'] or t['telegram_id']
        lines.append(f"#{t['id']} | {TICKET_STATUS_LABEL.get(t['status'],t['status'])} | {uname}\n  { (t['text'] or '')[:80]}")
        if t['status']=='open':
            rows.append([InlineKeyboardButton(text=f"Открыть #{t['id']}", callback_data=f"st_view:{t['id']}")])
        else:
            rows.append([InlineKeyboardButton(text=f"Посмотреть #{t['id']}", callback_data=f"st_view:{t['id']}")])
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="adm_support")])
    await safe_edit(cq, "\n".join(lines)[:3900], reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))

@router.callback_query(F.data=="adm_support_open")
async def adm_support_open(cq: CallbackQuery):
    if not can_manage_support(cq.from_user.id): await cq.answer("Нет доступа", show_alert=True); return
    await _show_tickets(cq, status='open', title='Открытые обращения'); await cq.answer()

@router.callback_query(F.data=="adm_support_active")
async def adm_support_active(cq: CallbackQuery):
    if not can_manage_support(cq.from_user.id): await cq.answer("Нет доступа", show_alert=True); return
    await _show_tickets(cq, status='accepted', title='Обращения в работе'); await cq.answer()

@router.callback_query(F.data=="adm_support_mine")
async def adm_support_mine(cq: CallbackQuery):
    if not can_manage_support(cq.from_user.id): await cq.answer("Нет доступа", show_alert=True); return
    await _show_tickets(cq, operator_id=cq.from_user.id, title='Мои обращения'); await cq.answer()

@router.callback_query(F.data=="adm_support_closed")
async def adm_support_closed(cq: CallbackQuery):
    if not can_manage_support(cq.from_user.id): await cq.answer("Нет доступа", show_alert=True); return
    await _show_tickets(cq, status='closed', title='Закрытые обращения'); await cq.answer()

@router.callback_query(F.data=="adm_support_stats")
async def adm_support_stats(cq: CallbackQuery):
    if not can_manage_support(cq.from_user.id): await cq.answer("Нет доступа", show_alert=True); return
    s=db_ticket_stats()
    avg = f"{s['avg_rating']:.2f}" if s['avg_rating'] is not None else "—"
    lines=[f"📊 <b>Статистика поддержки</b>\n",
           f"Всего обращений: <b>{s['total']}</b>",
           f"Открыто: <b>{s['open']}</b>",
           f"В работе: <b>{s['accepted']}</b>",
           f"Закрыто: <b>{s['closed']}</b>",
           f"Средняя оценка: <b>{avg}</b> ({s['ratings_count']} оценок)\n",
           "<b>Операторы:</b>"]
    for op in db_operator_stats()[:15]:
        name = op['operator_name'] or str(op['operator_id'])
        oavg = f"{op['avg_rating']:.2f}" if op['avg_rating'] is not None else "—"
        lines.append(f"• {name} (ID {op['operator_id']}) — тикетов: {op['tickets']}, закрыто: {op['closed_tickets']}, оценка: {oavg} ({op['ratings_count']})")
    await safe_edit(cq, "\n".join(lines)[:3900], reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="adm_support")]]))
    await cq.answer()

@router.callback_query(F.data.startswith("st_view:"))
async def st_view(cq: CallbackQuery):
    if not can_manage_support(cq.from_user.id): await cq.answer("Нет доступа", show_alert=True); return
    tid=int(cq.data.split(":")[1]); t=db_get_ticket(tid)
    if not t: await cq.answer("Не найдено", show_alert=True); return
    text_out=(f"🎧 <b>Обращение #{t['id']}</b>\n"
              f"Статус: {TICKET_STATUS_LABEL.get(t['status'],t['status'])}\n"
              f"Пользователь: {t['username'] or '—'}\n"
              f"Telegram ID: <code>{t['telegram_id']}</code>\n"
              f"Оператор: {t['operator_name'] or '—'}\n"
              f"Создано: {t['created_at']}\n\n"
              f"Текст:\n{t['text']}")
    rows=[]
    if t['status']=='open':
        rows.append([InlineKeyboardButton(text="✅ Принять", callback_data=f"st_accept:{tid}"), InlineKeyboardButton(text="❌ Отклонить", callback_data=f"st_decline:{tid}")])
    if t['status']=='accepted' and (is_owner(cq.from_user.id) or int(t['operator_id'] or 0)==cq.from_user.id):
        rows.append([InlineKeyboardButton(text="⚪ Закрыть", callback_data=f"st_force_close:{tid}")])
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="adm_support")])
    await safe_edit(cq, text_out[:3900], reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cq.answer()

@router.callback_query(F.data.startswith("st_force_close:"))
async def st_force_close(cq: CallbackQuery, state: FSMContext):
    if not can_manage_support(cq.from_user.id): await cq.answer("Нет доступа", show_alert=True); return
    tid=int(cq.data.split(":")[1])
    t=db_get_ticket(tid)
    if not t: await cq.answer("Не найдено", show_alert=True); return
    if not (is_owner(cq.from_user.id) or int(t['operator_id'] or 0)==cq.from_user.id):
        await cq.answer("Можно закрыть только своё обращение (или владелец).", show_alert=True); return
    await _close_ticket(cq.bot, tid, cq.from_user.id, None)
    await cq.answer("Закрыто")
    await st_view(cq)

# ---------- Users / balance / bans ----------
@router.callback_query(F.data=="adm_users")
async def adm_users(cq: CallbackQuery, state: FSMContext):
    if not (is_owner(cq.from_user.id) or is_moderator_role(cq.from_user.id)): await cq.answer("Нет доступа", show_alert=True); return
    await state.set_state(AdminBalance.user_query)
    await state.update_data(mode="view")
    await safe_edit(cq, "👥 Введите Telegram ID или @username пользователя для поиска:", reply_markup=admin_back_kb())
    await cq.answer()


@router.message(AdminBalance.user_query)
async def adm_balance_user(msg: Message, state: FSMContext):
    if not (is_owner(msg.from_user.id) or is_moderator_role(msg.from_user.id)): await state.clear(); return
    q=(msg.text or '').strip()
    user=None
    if q.lstrip('-').isdigit(): user=db_get_user(int(q))
    if not user and q.startswith('@'): user=db_get_user_by_username(q)
    if not user: user=db_find_user(q)
    if not user:
        await msg.answer("Пользователь не найден. Попробуйте ещё раз.", reply_markup=admin_back_kb()); return
    await state.update_data(target_uid=int(user['user_id']), mode=(await state.get_data()).get('mode','view'))
    # show profile
    text_out = user_profile_text(user)
    rows=[
        [InlineKeyboardButton(text="➕ Начислить", callback_data="adm_bal_add"), InlineKeyboardButton(text="➖ Списать", callback_data="adm_bal_sub")],
        [InlineKeyboardButton(text="📜 История операций", callback_data="adm_bal_hist")],
        [InlineKeyboardButton(text="🚫 Бан/Разбан", callback_data="adm_bal_ban")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_admin")],
    ]
    await state.set_state(AdminBalance.amount) # wait for action via buttons; amount state reused
    await state.update_data(target_uid=int(user['user_id']))
    await msg.answer(text_out, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))

def user_profile_text(user) -> str:
    uname = f"@{user['username']}" if user['username'] else '—'
    role = get_user_role(int(user['user_id']))
    bal = float(user['balance'] or 0)
    games = int(user['games_played'] or 0) if 'games_played' in user.keys() else 0
    wins = int(user['games_won'] or 0) if 'games_won' in user.keys() else 0
    losses = int(user['games_lost'] or 0) if 'games_lost' in user.keys() else 0
    reg = user['created_at'] if 'created_at' in user.keys() and user['created_at'] else '—'
    banned = 'Да' if int(user['banned'] or 0) else 'Нет'
    return (f"👤 <b>Профиль пользователя</b>\n\n"
            f"ID: <code>{user['user_id']}</code>\n"
            f"Имя: <b>{user['username'] or '—'}</b>\n"
            f"Username: {uname}\n"
            f"Роль: <b>{role_label(role)}</b>\n"
            f"Дата регистрации: <b>{reg}</b>\n"
            f"Баланс: <b>{bal:.2f}</b>\n"
            f"Игр сыграно: <b>{games}</b>\n"
            f"Побед: <b>{wins}</b>\n"
            f"Поражений: <b>{losses}</b>\n"
            f"Заблокирован: <b>{banned}</b>")

@router.callback_query(F.data=="adm_bal_hist")
async def adm_bal_hist(cq: CallbackQuery, state: FSMContext):
    data=await state.get_data(); uid=data.get('target_uid')
    if not uid: await cq.answer("Сначала выберите пользователя", show_alert=True); return
    rows=db_get_balance_history(int(uid), 15)
    lines=[f"📜 <b>История операций</b> для <code>{uid}</code>\n"]
    if not rows: lines.append("Операций нет.")
    for r in rows:
        sign = "+" if float(r['delta'])>=0 else ""
        lines.append(f"• {r['created_at']}: <b>{sign}{float(r['delta']):.2f}</b> — {r['reason'] or '—'}")
    await safe_edit(cq, "\n".join(lines)[:3900], reply_markup=admin_back_kb()); await cq.answer()

@router.callback_query(F.data=="adm_bal_ban")
async def adm_bal_ban(cq: CallbackQuery, state: FSMContext):
    if not (is_owner(cq.from_user.id) or is_moderator_role(cq.from_user.id)): await cq.answer("Нет доступа", show_alert=True); return
    data=await state.get_data(); uid=data.get('target_uid')
    if not uid: await cq.answer("Сначала выберите пользователя", show_alert=True); return
    u=db_get_user(int(uid))
    if not u: await cq.answer("Пользователь не найден", show_alert=True); return
    new = 0 if int(u['banned'] or 0) else 1
    db_set_user_banned(int(uid), new)
    await cq.answer("Статус бана обновлён", show_alert=True)
    u2=db_get_user(int(uid))
    await safe_edit(cq, user_profile_text(u2), reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_admin")]]))

@router.callback_query(F.data.in_({"adm_bal_add","adm_bal_sub"}))
async def adm_bal_addsub(cq: CallbackQuery, state: FSMContext):
    if not (is_owner(cq.from_user.id) or is_moderator_role(cq.from_user.id)): await cq.answer("Нет доступа", show_alert=True); return
    data=await state.get_data(); uid=data.get('target_uid')
    if not uid: await cq.answer("Сначала выберите пользователя", show_alert=True); return
    action = 'add' if cq.data=='adm_bal_add' else 'sub'
    await state.update_data(balance_action=action)
    await state.set_state(AdminBalance.amount)
    await safe_edit(cq, f"Введите сумму для {'начисления' if action=='add' else 'списания'} пользователю <code>{uid}</code>:", reply_markup=admin_back_kb())
    await cq.answer()

@router.message(AdminBalance.amount)
async def adm_bal_amount(msg: Message, state: FSMContext):
    # This state is also used as "profile shown" marker; distinguish by presence of balance_action
    data=await state.get_data()
    action=data.get('balance_action')
    uid=data.get('target_uid')
    if not action or not uid:
        # maybe user typed amount without choosing action; ignore politely
        return
    try:
        amount=float((msg.text or '').replace(',','.').strip())
    except Exception:
        await msg.answer("Введите число, например 100 или 100.5"); return
    if amount <= 0:
        await msg.answer("Сумма должна быть больше 0."); return
    delta = amount if action=='add' else -amount
    db_adjust_balance(int(uid), delta, f"Ручная операция администратора ({'начисление' if action=='add' else 'списание'})", msg.from_user.id)
    await state.update_data(balance_action=None)
    u=db_get_user(int(uid))
    await msg.answer(f"✅ Готово. Новый баланс: <b>{float(u['balance'] or 0):.2f}</b>", reply_markup=admin_back_kb())

@router.callback_query(F.data=="adm_bans")
async def adm_bans(cq: CallbackQuery, state: FSMContext):
    if not (is_owner(cq.from_user.id) or is_moderator_role(cq.from_user.id)): await cq.answer("Нет доступа", show_alert=True); return
    await state.set_state(AdminBanManage.user_query)
    await safe_edit(cq, "🚫 Введите Telegram ID или @username пользователя для бана/разбана:", reply_markup=admin_back_kb())
    await cq.answer()

@router.message(AdminBanManage.user_query)
async def adm_bans_do(msg: Message, state: FSMContext):
    if not (is_owner(msg.from_user.id) or is_moderator_role(msg.from_user.id)): await state.clear(); return
    q=(msg.text or '').strip()
    user=None
    if q.lstrip('-').isdigit(): user=db_get_user(int(q))
    if not user and q.startswith('@'): user=db_get_user_by_username(q)
    if not user: user=db_find_user(q)
    if not user: await msg.answer("Пользователь не найден."); return
    new = 0 if int(user['banned'] or 0) else 1
    db_set_user_banned(int(user['user_id']), new)
    await state.clear()
    await msg.answer(f"{'🚫 Пользователь заблокирован.' if new else '✅ Пользователь разблокирован.'}\nID: <code>{user['user_id']}</code>", reply_markup=admin_back_kb())


# ---------- Roles ----------
@router.callback_query(F.data=="adm_roles")
async def adm_roles(cq: CallbackQuery, state: FSMContext):
    if not is_owner(cq.from_user.id): await cq.answer("Только владелец", show_alert=True); return
    staff=db_list_staff()
    lines=["👑 <b>Управление ролями</b>\n"]
    for s in staff[:30]:
        uname=f"@{s['username']}" if s['username'] else str(s['user_id'])
        lines.append(f"• {uname} (<code>{s['user_id']}</code>) — {role_label(s['role'] or ('support' if s['is_helper'] else 'user'))}")
    rows=[
        [InlineKeyboardButton(text="➕ Назначить роль", callback_data="adm_role_set")],
        [InlineKeyboardButton(text="➖ Снять роль (сделать пользователем)", callback_data="adm_role_clear")],
        [InlineKeyboardButton(text="👑 Передать права владельца", callback_data="adm_owner_transfer")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_admin")],
    ]
    await safe_edit(cq, "\n".join(lines)[:3900], reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cq.answer()

@router.callback_query(F.data=="adm_role_set")
async def adm_role_set(cq: CallbackQuery, state: FSMContext):
    if not is_owner(cq.from_user.id): await cq.answer("Только владелец", show_alert=True); return
    await state.set_state(AdminRoleManage.user_query)
    await state.update_data(mode='set')
    await safe_edit(cq, "Введите Telegram ID или @username пользователя:", reply_markup=admin_back_kb("adm_roles"))
    await cq.answer()

@router.callback_query(F.data=="adm_role_clear")
async def adm_role_clear(cq: CallbackQuery, state: FSMContext):
    if not is_owner(cq.from_user.id): await cq.answer("Только владелец", show_alert=True); return
    await state.set_state(AdminRoleManage.user_query)
    await state.update_data(mode='clear')
    await safe_edit(cq, "Введите Telegram ID или @username пользователя для снятия роли:", reply_markup=admin_back_kb("adm_roles"))
    await cq.answer()

@router.message(AdminRoleManage.user_query)
async def adm_role_user(msg: Message, state: FSMContext):
    if not is_owner(msg.from_user.id): await state.clear(); return
    q=(msg.text or '').strip()
    user=None
    if q.lstrip('-').isdigit(): user=db_get_user(int(q))
    if not user and q.startswith('@'): user=db_get_user_by_username(q)
    if not user: user=db_find_user(q)
    if not user:
        await msg.answer("Пользователь не найден."); return
    data=await state.get_data()
    if data.get('mode')=='clear':
        if is_owner(int(user['user_id'])) and int(user['user_id']) != msg.from_user.id:
            # don't allow removing other owner blindly; only transfer flow
            await msg.answer("Нельзя снять роль владельца через этот пункт. Используйте передачу прав владельца.", reply_markup=admin_back_kb('adm_roles'))
            await state.clear(); return
        db_set_role(int(user['user_id']), 'user')
        await state.clear()
        await msg.answer(f"✅ Роль снята. Пользователь {user['user_id']} теперь обычный пользователь.", reply_markup=admin_back_kb('adm_roles'))
        return
    if data.get('mode')=='owner_transfer':
        target=int(user['user_id'])
        if target == msg.from_user.id:
            await msg.answer("Вы уже владелец."); return
        OWNER_TRANSFER_CONFIRM[msg.from_user.id]=target
        await state.clear()
        kb=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✅ Подтвердить передачу", callback_data=f"owner_transfer_confirm:{target}")],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="adm_roles")],
        ])
        await msg.answer(f"⚠️ Вы уверены, что хотите передать права владельца пользователю <code>{target}</code>?\n\nПосле передачи новый владелец получит полный доступ.", reply_markup=kb)
        return
    await state.update_data(target_uid=int(user['user_id']))
    await state.set_state(AdminRoleManage.role)
    rows=[[InlineKeyboardButton(text="🎧 Техподдержка", callback_data="setrole:support")],
          [InlineKeyboardButton(text="🛡 Модератор", callback_data="setrole:moderator")],
          [InlineKeyboardButton(text="👤 Пользователь", callback_data="setrole:user")],
          [InlineKeyboardButton(text="⬅️ Отмена", callback_data="adm_roles")]]
    await msg.answer(f"Выберите роль для <code>{user['user_id']}</code>:", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))

@router.callback_query(F.data.startswith("setrole:"))
async def setrole_cb(cq: CallbackQuery, state: FSMContext):
    if not is_owner(cq.from_user.id): await cq.answer("Только владелец", show_alert=True); return
    role=cq.data.split(":")[1]
    data=await state.get_data(); uid=data.get('target_uid')
    if not uid: await cq.answer("Сначала выберите пользователя", show_alert=True); return
    if role == 'owner':
        await cq.answer("Передача владельца — отдельным пунктом.", show_alert=True); return
    db_set_role(int(uid), role)
    await state.clear()
    await safe_edit(cq, f"✅ Роль для <code>{uid}</code> установлена: {role_label(role)}", reply_markup=admin_back_kb('adm_roles'))
    await cq.answer()

@router.callback_query(F.data=="adm_owner_transfer")
async def adm_owner_transfer(cq: CallbackQuery, state: FSMContext):
    if not is_owner(cq.from_user.id): await cq.answer("Только владелец", show_alert=True); return
    await state.set_state(AdminRoleManage.user_query)
    await state.update_data(mode='owner_transfer')
    await safe_edit(cq, "👑 <b>Передача прав владельца</b>\n\nВведите Telegram ID нового владельца.\n⚠️ Действие потребует подтверждения.", reply_markup=admin_back_kb('adm_roles'))
    await cq.answer()

@router.callback_query(F.data.startswith("owner_transfer_confirm:"))
async def owner_transfer_confirm(cq: CallbackQuery):
    if not is_owner(cq.from_user.id): await cq.answer("Только владелец", show_alert=True); return
    target=int(cq.data.split(":")[1])
    if OWNER_TRANSFER_CONFIRM.get(cq.from_user.id) != target:
        await cq.answer("Подтверждение не найдено, начните заново.", show_alert=True); return
    OWNER_TRANSFER_CONFIRM.pop(cq.from_user.id, None)
    # add new owner, keep old owner as owner too? safer to demote current only if not in ADMIN_IDS env
    db_set_role(target, 'owner')
    # demote current executor unless hardcoded in ADMIN_IDS
    if cq.from_user.id not in ADMIN_IDS:
        db_set_role(cq.from_user.id, 'moderator')
    db_set_setting('last_owner_transfer', f'{cq.from_user.id}->{target} at {time.strftime("%Y-%m-%d %H:%M:%S")}')
    await safe_edit(cq, f"✅ Права владельца переданы пользователю <code>{target}</code>.", reply_markup=admin_back_kb('adm_roles'))
    try:
        await cq.bot.send_message(target, "👑 Вам переданы права владельца бота.")
    except Exception: pass
    await cq.answer()

# ---------- Games management & probabilities ----------
@router.callback_query(F.data=="adm_games")
async def adm_games(cq: CallbackQuery):
    if not (is_owner(cq.from_user.id) or is_moderator_role(cq.from_user.id)): await cq.answer("Нет доступа", show_alert=True); return
    rows=db_get_game_settings()
    lines=["🎮 <b>Управление играми</b>\n"]
    kb=[]
    for g in rows:
        status="✅" if int(g['enabled']) else "❌"
        lines.append(f"{status} {g['display_name']} (<code>{g['game_key']}</code>) — шанс {float(g['win_chance']):.1f}%")
        kb.append([InlineKeyboardButton(text=f"{status} {g['display_name']}", callback_data=f"adm_game_toggle:{g['game_key']}")])
    kb.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_admin")])
    await safe_edit(cq, "\n".join(lines)[:3900], reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))
    await cq.answer()

@router.callback_query(F.data.startswith("adm_game_toggle:"))
async def adm_game_toggle(cq: CallbackQuery):
    if not (is_owner(cq.from_user.id) or is_moderator_role(cq.from_user.id)): await cq.answer("Нет доступа", show_alert=True); return
    key=cq.data.split(":",1)[1]
    g=db_get_game_setting(key)
    if not g: await cq.answer("Игра не найдена", show_alert=True); return
    db_set_game_setting(key, enabled=0 if int(g['enabled']) else 1)
    await cq.answer("Обновлено")
    await adm_games(cq)

@router.callback_query(F.data=="adm_probs")
async def adm_probs(cq: CallbackQuery):
    if not (is_owner(cq.from_user.id) or is_moderator_role(cq.from_user.id)): await cq.answer("Нет доступа", show_alert=True); return
    rows=db_get_game_settings()
    gchance=db_global_win_chance()
    lines=[f"🎲 <b>Вероятности</b>\n\nГлобальный шанс выигрыша: <b>{gchance:.1f}%</b>\n"]
    kb=[[InlineKeyboardButton(text="🌐 Изменить глобальный шанс", callback_data="adm_prob_global")]]
    for g in rows:
        lines.append(f"• {g['display_name']}: {float(g['win_chance']):.1f}% (мин: {float(g['min_reward'] or 0):.2f}, макс: {float(g['max_reward'] or 0):.2f})")
        kb.append([InlineKeyboardButton(text=f"🎲 {g['display_name']}", callback_data=f"adm_prob_game:{g['game_key']}")])
    kb.append([InlineKeyboardButton(text="🔄 Сбросить к стандартным (40%)", callback_data="adm_prob_reset")])
    kb.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_admin")])
    await safe_edit(cq, "\n".join(lines)[:3900], reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))
    await cq.answer()

@router.callback_query(F.data=="adm_prob_global")
async def adm_prob_global(cq: CallbackQuery, state: FSMContext):
    if not (is_owner(cq.from_user.id) or is_moderator_role(cq.from_user.id)): await cq.answer("Нет доступа", show_alert=True); return
    await state.set_state(AdminProb.value)
    await state.update_data(mode='global')
    await safe_edit(cq, "Введите глобальный шанс выигрыша (0-100):", reply_markup=admin_back_kb('adm_probs'))
    await cq.answer()

@router.callback_query(F.data=="adm_prob_reset")
async def adm_prob_reset(cq: CallbackQuery):
    if not (is_owner(cq.from_user.id) or is_moderator_role(cq.from_user.id)): await cq.answer("Нет доступа", show_alert=True); return
    db_set_global_win_chance(40.0)
    db_reset_game_settings()
    await cq.answer("Сброшено к 40%", show_alert=True)
    await adm_probs(cq)

@router.callback_query(F.data.startswith("adm_prob_game:"))
async def adm_prob_game(cq: CallbackQuery, state: FSMContext):
    if not (is_owner(cq.from_user.id) or is_moderator_role(cq.from_user.id)): await cq.answer("Нет доступа", show_alert=True); return
    key=cq.data.split(":",1)[1]; g=db_get_game_setting(key)
    if not g: await cq.answer("Не найдено", show_alert=True); return
    await state.update_data(mode='game', game_key=key)
    await state.set_state(AdminProb.value)
    await safe_edit(cq, f"Настройка <b>{g['display_name']}</b>\nТекущий шанс: {float(g['win_chance']):.1f}%\nМин. награда: {float(g['min_reward'] or 0):.2f}\nМакс. награда: {float(g['max_reward'] or 0):.2f}\n\nОтправьте: <code>шанс мин макс</code>\nПример: <code>40 10 500</code>", reply_markup=admin_back_kb('adm_probs'))
    await cq.answer()

@router.message(AdminProb.value)
async def adm_prob_value(msg: Message, state: FSMContext):
    if not (is_owner(msg.from_user.id) or is_moderator_role(msg.from_user.id)): await state.clear(); return
    data=await state.get_data(); mode=data.get('mode')
    txt=(msg.text or '').replace(',','.').strip()
    try:
        if mode=='global':
            v=float(txt); db_set_global_win_chance(v)
            await state.clear(); await msg.answer(f"✅ Глобальный шанс установлен: {db_global_win_chance():.1f}%", reply_markup=admin_back_kb('adm_probs'))
            return
        if mode=='game':
            parts=txt.split()
            chance=float(parts[0])
            mn=float(parts[1]) if len(parts)>1 else float(db_get_game_setting(data['game_key'])['min_reward'] or 0)
            mx=float(parts[2]) if len(parts)>2 else float(db_get_game_setting(data['game_key'])['max_reward'] or 0)
            chance=max(0.0,min(100.0,chance))
            if mn<0 or mx<0 or (mx>0 and mn>mx): 
                await msg.answer("Некорректные мин/макс."); return
            db_set_game_setting(data['game_key'], win_chance=chance, min_reward=mn, max_reward=mx)
            await state.clear(); await msg.answer("✅ Настройки игры сохранены.", reply_markup=admin_back_kb('adm_probs'))
            return
    except Exception:
        await msg.answer("Ошибка формата. Пример: 40 или 40 10 500")


# ---------- Promos admin ----------
@router.callback_query(F.data=="adm_promos")
async def adm_promos(cq: CallbackQuery, state: FSMContext):
    if not (is_owner(cq.from_user.id) or is_moderator_role(cq.from_user.id)): await cq.answer("Нет доступа", show_alert=True); return
    await state.clear()
    promos=db_promo_list()
    lines=["🎟 <b>Промокоды</b>\n"]
    for p in promos[:15]:
        exp = format_promo_expiry(p['expires_at']) if 'expires_at' in p.keys() else '—'
        active = '✅' if int(p['active']) else '❌'
        uses = db_promo_stats(int(p['id']))
        max_uses = int(p['max_uses'] or 0) if 'max_uses' in p.keys() else 0
        lines.append(f"{active} <code>{p['code']}</code> +{float(p['amount']):.2f} | использований: {uses}/{max_uses or '∞'} | до: {exp}")
    rows=[
        [InlineKeyboardButton(text="➕ Создать промокод", callback_data="adm_promo_new")],
        [InlineKeyboardButton(text="🚫 Деактивировать по ID", callback_data="adm_promo_off")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_admin")],
    ]
    await safe_edit(cq, "\n".join(lines)[:3900], reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cq.answer()

@router.callback_query(F.data=="adm_promo_new")
async def adm_promo_new(cq: CallbackQuery, state: FSMContext):
    if not (is_owner(cq.from_user.id) or is_moderator_role(cq.from_user.id)): await cq.answer("Нет доступа", show_alert=True); return
    await state.set_state(AdminPromoFSM.code)
    await safe_edit(cq, "Введите код промокода:", reply_markup=admin_back_kb('adm_promos'))
    await cq.answer()

@router.message(AdminPromoFSM.code)
async def adm_promo_code(msg: Message, state: FSMContext):
    await state.update_data(code=(msg.text or '').strip().upper())
    await state.set_state(AdminPromoFSM.amount)
    await msg.answer("Введите сумму награды (число):")

@router.message(AdminPromoFSM.amount)
async def adm_promo_amount(msg: Message, state: FSMContext):
    try: amount=float((msg.text or '').replace(',','.'))
    except: await msg.answer("Введите число."); return
    await state.update_data(amount=amount)
    await state.set_state(AdminPromoFSM.max_uses)
    await msg.answer("Введите лимит активаций (0 = без лимита):")

@router.message(AdminPromoFSM.max_uses)
async def adm_promo_max(msg: Message, state: FSMContext):
    try: max_uses=int((msg.text or '0').strip())
    except: await msg.answer("Введите целое число."); return
    await state.update_data(max_uses=max_uses)
    await state.set_state(AdminPromoFSM.per_user)
    await msg.answer("Лимит на одного пользователя? (1 = да, 0 = нет):")

@router.message(AdminPromoFSM.per_user)
async def adm_promo_per(msg: Message, state: FSMContext):
    per = 1 if (msg.text or '1').strip() != '0' else 0
    await state.update_data(per_user=per)
    await state.set_state(AdminPromoFSM.expires)
    await msg.answer("Срок действия в днях (0 = бессрочно):")

@router.message(AdminPromoFSM.expires)
async def adm_promo_exp(msg: Message, state: FSMContext):
    try: days=int((msg.text or '0').strip())
    except: await msg.answer("Введите число дней."); return
    data=await state.get_data()
    expires_at = (time.time() + days*86400) if days>0 else None
    db_promo_create(data['code'], data['amount'], 0.0, expires_at, data.get('max_uses',0), data.get('per_user',1))
    await state.clear()
    await msg.answer(f"✅ Промокод <code>{data['code']}</code> создан.", reply_markup=admin_back_kb('adm_promos'))

@router.callback_query(F.data=="adm_promo_off")
async def adm_promo_off(cq: CallbackQuery, state: FSMContext):
    if not (is_owner(cq.from_user.id) or is_moderator_role(cq.from_user.id)): await cq.answer("Нет доступа", show_alert=True); return
    await state.set_state(AdminPromoFSM.code)
    await state.update_data(mode='off')
    await safe_edit(cq, "Введите ID промокода для деактивации:", reply_markup=admin_back_kb('adm_promos'))
    await cq.answer()

# ---------- Giveaways admin ----------
@router.callback_query(F.data=="adm_giveaways")
async def adm_giveaways(cq: CallbackQuery):
    if not (is_owner(cq.from_user.id) or is_moderator_role(cq.from_user.id)): await cq.answer("Нет доступа", show_alert=True); return
    gws=db_giveaway_list(active_only=False)
    lines=["🎁 <b>Розыгрыши</b>\n"]
    for g in gws[:15]:
        lines.append(f"#{g['id']} {'🟢' if g['status']=='active' else '⚪'} {g['title']} | участников: {len(db_giveaway_entries(int(g['id'])))}")
    rows=[[InlineKeyboardButton(text="➕ Создать розыгрыш", callback_data="adm_gw_new")],
          [InlineKeyboardButton(text="🏁 Завершить/выбрать победителей (ID)", callback_data="adm_gw_finish")],
          [InlineKeyboardButton(text="📜 Победители (ID)", callback_data="adm_gw_winners")],
          [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_admin")]]
    await safe_edit(cq, "\n".join(lines)[:3900], reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cq.answer()

@router.callback_query(F.data=="adm_gw_new")
async def adm_gw_new(cq: CallbackQuery, state: FSMContext):
    if not (is_owner(cq.from_user.id) or is_moderator_role(cq.from_user.id)): await cq.answer("Нет доступа", show_alert=True); return
    await state.set_state(AdminGiveawayFSM.title)
    await safe_edit(cq, "Название розыгрыша:", reply_markup=admin_back_kb('adm_giveaways')); await cq.answer()


@router.message(AdminGiveawayFSM.description)
async def adm_gw_desc(msg: Message, state: FSMContext):
    await state.update_data(description=(msg.text or '').strip()); await state.set_state(AdminGiveawayFSM.prize); await msg.answer("Приз:")

@router.message(AdminGiveawayFSM.prize)
async def adm_gw_prize(msg: Message, state: FSMContext):
    await state.update_data(prize=(msg.text or '').strip()); await state.set_state(AdminGiveawayFSM.winners); await msg.answer("Количество победителей:")

@router.message(AdminGiveawayFSM.winners)
async def adm_gw_winners_count(msg: Message, state: FSMContext):
    try: n=max(1,int((msg.text or '1').strip()))
    except: n=1
    await state.update_data(winners=n); await state.set_state(AdminGiveawayFSM.ends); await msg.answer("Дата завершения (текст, например 2026-12-31 18:00) или '-' если без даты:")

@router.message(AdminGiveawayFSM.ends)
async def adm_gw_ends(msg: Message, state: FSMContext):
    ends=(msg.text or '').strip()
    if ends=='-': ends=None
    data=await state.get_data()
    gid=db_giveaway_create(data['title'], data['description'], data['prize'], data['winners'], ends)
    await state.clear()
    await msg.answer(f"✅ Розыгрыш #{gid} создан.", reply_markup=admin_back_kb('adm_giveaways'))

@router.callback_query(F.data=="adm_gw_finish")
async def adm_gw_finish(cq: CallbackQuery, state: FSMContext):
    if not (is_owner(cq.from_user.id) or is_moderator_role(cq.from_user.id)): await cq.answer("Нет доступа", show_alert=True); return
    await state.set_state(AdminGiveawayFSM.title) # reuse
    await state.update_data(mode='finish')
    await safe_edit(cq, "Введите ID розыгрыша для завершения и выбора победителей:", reply_markup=admin_back_kb('adm_giveaways')); await cq.answer()

@router.callback_query(F.data=="adm_gw_winners")
async def adm_gw_winners_ask(cq: CallbackQuery, state: FSMContext):
    if not (is_owner(cq.from_user.id) or is_moderator_role(cq.from_user.id)): await cq.answer("Нет доступа", show_alert=True); return
    await state.set_state(AdminGiveawayFSM.title)
    await state.update_data(mode='winners')
    await safe_edit(cq, "Введите ID розыгрыша для просмотра победителей:", reply_markup=admin_back_kb('adm_giveaways')); await cq.answer()

@router.message(AdminGiveawayFSM.title)
async def adm_gw_title_router(msg: Message, state: FSMContext):
    data=await state.get_data(); mode=data.get('mode')
    txt=(msg.text or '').strip()
    if mode=='finish':
        if not txt.isdigit(): await msg.answer("Введите ID числом."); return
        winners=db_giveaway_finish(int(txt))
        await state.clear()
        if not winners:
            await msg.answer("Розыгрыш не найден, уже завершён или нет участников.", reply_markup=admin_back_kb('adm_giveaways')); return
        lines=[f"🏁 Победители розыгрыша #{txt}:"]
        for w in winners:
            lines.append(f"• {w['username'] or w['user_id']} (<code>{w['user_id']}</code>)")
            try: await msg.bot.send_message(int(w['user_id']), f"🎉 Вы победили в розыгрыше #{txt}! Приз: {w['prize']}")
            except Exception: pass
        await msg.answer("\n".join(lines), reply_markup=admin_back_kb('adm_giveaways')); return
    if mode=='winners':
        if not txt.isdigit(): await msg.answer("Введите ID числом."); return
        winners=db_giveaway_winners(int(txt))
        await state.clear()
        if not winners: await msg.answer("Победителей нет или розыгрыш не найден.", reply_markup=admin_back_kb('adm_giveaways')); return
        lines=[f"📜 Победители розыгрыша #{txt}:"]
        for w in winners: lines.append(f"• {w['username'] or w['user_id']} (<code>{w['user_id']}</code>) — {w['prize']}")
        await msg.answer("\n".join(lines), reply_markup=admin_back_kb('adm_giveaways')); return
    # default create flow
    await state.update_data(title=txt); await state.set_state(AdminGiveawayFSM.description); await msg.answer("Описание:")

# ---------- Vacancies admin ----------
@router.callback_query(F.data=="adm_vacancies")
async def adm_vacancies(cq: CallbackQuery):
    if not is_owner(cq.from_user.id): await cq.answer("Только владелец", show_alert=True); return
    vacs=db_vacancy_list(active_only=False)
    lines=["💼 <b>Вакансии</b>\n"]
    for v in vacs[:15]:
        lines.append(f"#{v['id']} {'✅' if int(v['is_active']) else '❌'} {v['title']}")
    rows=[[InlineKeyboardButton(text="➕ Добавить", callback_data="adm_vac_new")],
          [InlineKeyboardButton(text="✏️ Изменить (ID)", callback_data="adm_vac_edit")],
          [InlineKeyboardButton(text="🗑 Удалить (ID)", callback_data="adm_vac_del")],
          [InlineKeyboardButton(text="🔁 Вкл/Выкл (ID)", callback_data="adm_vac_toggle")],
          [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_admin")]]
    await safe_edit(cq, "\n".join(lines)[:3900], reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)); await cq.answer()

@router.callback_query(F.data=="adm_vac_new")
async def adm_vac_new(cq: CallbackQuery, state: FSMContext):
    if not is_owner(cq.from_user.id): await cq.answer("Только владелец", show_alert=True); return
    await state.set_state(AdminVacancyFSM.title)
    await safe_edit(cq, "Введите название профессии:", reply_markup=admin_back_kb('adm_vacancies')); await cq.answer()

@router.message(AdminVacancyFSM.title)
async def av_title(msg: Message, state: FSMContext):
    data=await state.get_data(); mode=data.get('mode')
    if mode in ('edit','delete','toggle'):
        if not (msg.text or '').strip().isdigit(): await msg.answer("Введите ID числом."); return
        vid=int(msg.text.strip())
        if mode=='delete':
            db_vacancy_delete(vid); await state.clear(); await msg.answer("✅ Вакансия удалена.", reply_markup=admin_back_kb('adm_vacancies')); return
        if mode=='toggle':
            v=db_vacancy_get(vid)
            if not v: await msg.answer("Не найдено."); return
            db_vacancy_update(vid, is_active=0 if int(v['is_active']) else 1); await state.clear(); await msg.answer("✅ Статус вакансии переключён.", reply_markup=admin_back_kb('adm_vacancies')); return
        if mode=='edit':
            v=db_vacancy_get(vid)
            if not v: await msg.answer("Не найдено."); return
            await state.update_data(edit_id=vid, mode='edit_field')
            rows=[[InlineKeyboardButton(text="Название", callback_data="vacf:title")],[InlineKeyboardButton(text="Описание", callback_data="vacf:description")],[InlineKeyboardButton(text="Зарплата", callback_data="vacf:salary")],[InlineKeyboardButton(text="Требования", callback_data="vacf:requirements")]]
            await msg.answer("Что изменить?", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)); return
    await state.update_data(title=(msg.text or '').strip()); await state.set_state(AdminVacancyFSM.description); await msg.answer("Введите описание:")

@router.message(AdminVacancyFSM.description)
async def av_desc(msg: Message, state: FSMContext):
    data=await state.get_data(); mode=data.get('mode')
    if mode=='edit_value':
        vid=data.get('edit_id'); field=data.get('edit_field')
        db_vacancy_update(int(vid), **{field:(msg.text or '').strip()})
        await state.clear(); await msg.answer("✅ Вакансия обновлена.", reply_markup=admin_back_kb('adm_vacancies')); return
    await state.update_data(description=(msg.text or '').strip()); await state.set_state(AdminVacancyFSM.salary); await msg.answer("Введите зарплату:")

@router.message(AdminVacancyFSM.salary)
async def av_salary(msg: Message, state: FSMContext):
    await state.update_data(salary=(msg.text or '').strip()); await state.set_state(AdminVacancyFSM.requirements); await msg.answer("Введите дополнительные требования (или '-' если нет):")

@router.message(AdminVacancyFSM.requirements)
async def av_req(msg: Message, state: FSMContext):
    req=(msg.text or '').strip()
    if req=='-': req=''
    data=await state.get_data()
    vid=db_vacancy_create(data['title'], data['description'], data['salary'], req)
    await state.clear()
    await msg.answer(f"✅ Вакансия #{vid} создана.", reply_markup=admin_back_kb('adm_vacancies'))

@router.callback_query(F.data=="adm_vac_edit")
async def adm_vac_edit(cq: CallbackQuery, state: FSMContext):
    if not is_owner(cq.from_user.id): await cq.answer("Только владелец", show_alert=True); return
    await state.set_state(AdminVacancyFSM.title); await state.update_data(mode='edit')
    await safe_edit(cq, "Введите ID вакансии для изменения:", reply_markup=admin_back_kb('adm_vacancies')); await cq.answer()

@router.callback_query(F.data=="adm_vac_del")
async def adm_vac_del(cq: CallbackQuery, state: FSMContext):
    if not is_owner(cq.from_user.id): await cq.answer("Только владелец", show_alert=True); return
    await state.set_state(AdminVacancyFSM.title); await state.update_data(mode='delete')
    await safe_edit(cq, "Введите ID вакансии для удаления:", reply_markup=admin_back_kb('adm_vacancies')); await cq.answer()

@router.callback_query(F.data=="adm_vac_toggle")
async def adm_vac_toggle(cq: CallbackQuery, state: FSMContext):
    if not is_owner(cq.from_user.id): await cq.answer("Только владелец", show_alert=True); return
    await state.set_state(AdminVacancyFSM.title); await state.update_data(mode='toggle')
    await safe_edit(cq, "Введите ID вакансии для включения/выключения:", reply_markup=admin_back_kb('adm_vacancies')); await cq.answer()

@router.callback_query(F.data.startswith("vacf:"))
async def vacf(cq: CallbackQuery, state: FSMContext):
    if not is_owner(cq.from_user.id): await cq.answer("Только владелец", show_alert=True); return
    field=cq.data.split(":",1)[1]
    await state.update_data(edit_field=field, mode='edit_value')
    await state.set_state(AdminVacancyFSM.description) # reuse for text input
    await safe_edit(cq, f"Введите новое значение для поля <b>{field}</b>:", reply_markup=admin_back_kb('adm_vacancies'))
    await cq.answer()


# ---------- Tasks admin ----------
@router.callback_query(F.data=="adm_tasks")
async def adm_tasks(cq: CallbackQuery):
    if not is_owner(cq.from_user.id): await cq.answer("Только владелец", show_alert=True); return
    tasks=db_task_list(active_only=False)
    lines=["📋 <b>Задания</b>\n"]
    for t in tasks[:15]:
        lines.append(f"#{t['id']} {'✅' if int(t['is_active']) else '❌'} {t['title']} (+{float(t['reward'] or 0):.2f})")
    rows=[[InlineKeyboardButton(text="➕ Создать", callback_data="adm_task_new")],
          [InlineKeyboardButton(text="✏️ Изменить (ID)", callback_data="adm_task_edit")],
          [InlineKeyboardButton(text="🗑 Удалить (ID)", callback_data="adm_task_del")],
          [InlineKeyboardButton(text="🔁 Вкл/Выкл (ID)", callback_data="adm_task_toggle")],
          [InlineKeyboardButton(text="📊 Статистика выполнений", callback_data="adm_task_stats")],
          [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_admin")]]
    await safe_edit(cq, "\n".join(lines)[:3900], reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)); await cq.answer()

@router.callback_query(F.data=="adm_task_new")
async def adm_task_new(cq: CallbackQuery, state: FSMContext):
    if not is_owner(cq.from_user.id): await cq.answer("Только владелец", show_alert=True); return
    await state.set_state(AdminTaskFSM.title); await state.update_data(mode='new')
    await safe_edit(cq, "Название задания:", reply_markup=admin_back_kb('adm_tasks')); await cq.answer()

@router.message(AdminTaskFSM.title)
async def at_title(msg: Message, state: FSMContext):
    data=await state.get_data(); mode=data.get('mode')
    txt=(msg.text or '').strip()
    if mode in ('edit','delete','toggle'):
        if not txt.isdigit(): await msg.answer("Введите ID числом."); return
        tid=int(txt)
        if mode=='delete':
            db_task_delete(tid); await state.clear(); await msg.answer("✅ Задание удалено.", reply_markup=admin_back_kb('adm_tasks')); return
        if mode=='toggle':
            t=db_task_get(tid)
            if not t: await msg.answer("Не найдено."); return
            db_task_update(tid, is_active=0 if int(t['is_active']) else 1); await state.clear(); await msg.answer("✅ Статус переключён.", reply_markup=admin_back_kb('adm_tasks')); return
        if mode=='edit':
            t=db_task_get(tid)
            if not t: await msg.answer("Не найдено."); return
            await state.update_data(edit_id=tid, mode='edit_field')
            rows=[[InlineKeyboardButton(text="Название", callback_data="taskf:title")],[InlineKeyboardButton(text="Описание", callback_data="taskf:description")],[InlineKeyboardButton(text="Награда", callback_data="taskf:reward")],[InlineKeyboardButton(text="Ссылка на канал", callback_data="taskf:channel_url")],[InlineKeyboardButton(text="ID/username канала для проверки", callback_data="taskf:channel_id")]]
            await msg.answer("Что изменить?", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)); return
    await state.update_data(title=txt); await state.set_state(AdminTaskFSM.description); await msg.answer("Описание задания:")

@router.message(AdminTaskFSM.description)
async def at_desc(msg: Message, state: FSMContext):
    data=await state.get_data()
    if data.get('mode')=='edit_value':
        tid=data.get('edit_id'); field=data.get('edit_field'); val=(msg.text or '').strip()
        if field=='reward':
            try: val=float(val.replace(',','.'))
            except: await msg.answer("Введите число."); return
        if field=='channel_url':
            url,cid=parse_channel_ref(val)
            db_task_update(int(tid), channel_url=url, channel_id=cid)
            await state.clear(); await msg.answer("✅ Задание обновлено (ссылка и ID канала сохранены).", reply_markup=admin_back_kb('adm_tasks')); return
        db_task_update(int(tid), **{field:val})
        await state.clear(); await msg.answer("✅ Задание обновлено.", reply_markup=admin_back_kb('adm_tasks')); return
    await state.update_data(description=(msg.text or '').strip()); await state.set_state(AdminTaskFSM.reward); await msg.answer("Награда (число):")

@router.message(AdminTaskFSM.reward)
async def at_reward(msg: Message, state: FSMContext):
    try: reward=float((msg.text or '0').replace(',','.'))
    except: await msg.answer("Введите число."); return
    await state.update_data(reward=reward); await state.set_state(AdminTaskFSM.channel)
    await msg.answer("Ссылка на канал или @username (или '-' если проверка не нужна):")

@router.message(AdminTaskFSM.channel)
async def at_channel(msg: Message, state: FSMContext):
    txt=(msg.text or '').strip()
    channel_url=''; channel_id=''
    if txt and txt!='-':
        channel_url, channel_id = parse_channel_ref(txt)
    data=await state.get_data()
    tid=db_task_create(data['title'], data['description'], data.get('reward',0), channel_url, channel_id, 'subscribe' if channel_id else 'manual')
    await state.clear()
    warn = "" if channel_id or txt=='-' else "\n⚠️ Не удалось определить ID канала. Для проверки подписки укажите @username или числовой ID канала."
    await msg.answer(f"✅ Задание #{tid} создано.{warn}", reply_markup=admin_back_kb('adm_tasks'))

@router.callback_query(F.data=="adm_task_edit")
async def adm_task_edit(cq: CallbackQuery, state: FSMContext):
    if not is_owner(cq.from_user.id): await cq.answer("Только владелец", show_alert=True); return
    await state.set_state(AdminTaskFSM.title); await state.update_data(mode='edit')
    await safe_edit(cq, "Введите ID задания для изменения:", reply_markup=admin_back_kb('adm_tasks')); await cq.answer()

@router.callback_query(F.data=="adm_task_del")
async def adm_task_del(cq: CallbackQuery, state: FSMContext):
    if not is_owner(cq.from_user.id): await cq.answer("Только владелец", show_alert=True); return
    await state.set_state(AdminTaskFSM.title); await state.update_data(mode='delete')
    await safe_edit(cq, "Введите ID задания для удаления:", reply_markup=admin_back_kb('adm_tasks')); await cq.answer()

@router.callback_query(F.data=="adm_task_toggle")
async def adm_task_toggle(cq: CallbackQuery, state: FSMContext):
    if not is_owner(cq.from_user.id): await cq.answer("Только владелец", show_alert=True); return
    await state.set_state(AdminTaskFSM.title); await state.update_data(mode='toggle')
    await safe_edit(cq, "Введите ID задания для вкл/выкл:", reply_markup=admin_back_kb('adm_tasks')); await cq.answer()

@router.callback_query(F.data.startswith("taskf:"))
async def taskf(cq: CallbackQuery, state: FSMContext):
    if not is_owner(cq.from_user.id): await cq.answer("Только владелец", show_alert=True); return
    field=cq.data.split(":",1)[1]
    await state.update_data(edit_field=field, mode='edit_value')
    await state.set_state(AdminTaskFSM.description)
    hint = "Введите новое значение."
    if field=='channel_url': hint="Введите ссылку/@username/ID канала. Будет сохранена и ссылка, и ID для проверки."
    await safe_edit(cq, hint, reply_markup=admin_back_kb('adm_tasks')); await cq.answer()

@router.callback_query(F.data=="adm_task_stats")
async def adm_task_stats(cq: CallbackQuery):
    if not is_owner(cq.from_user.id): await cq.answer("Только владелец", show_alert=True); return
    rows=db_task_stats()
    lines=["📊 <b>Статистика заданий</b>\n"]
    for r in rows[:30]:
        lines.append(f"#{r['id']} {r['title']} — выполнений: {r['completions']}, выплачено: {float(r['total_paid'] or 0):.2f}")
    await safe_edit(cq, "\n".join(lines)[:3900], reply_markup=admin_back_kb('adm_tasks')); await cq.answer()

# ---------- Stats / Settings / Balance menu ----------
@router.callback_query(F.data=="adm_stats")
async def adm_stats(cq: CallbackQuery):
    if not (is_owner(cq.from_user.id) or is_moderator_role(cq.from_user.id)): await cq.answer("Нет доступа", show_alert=True); return
    c=db_conn()
    users=c.execute("SELECT COUNT(*) c FROM users").fetchone()['c']
    reg=c.execute("SELECT COUNT(*) c FROM users WHERE registered=1").fetchone()['c']
    banned=c.execute("SELECT COUNT(*) c FROM users WHERE banned=1").fetchone()['c']
    total_bal=c.execute("SELECT COALESCE(SUM(balance),0) s FROM users").fetchone()['s']
    games=c.execute("SELECT COUNT(*) c, COALESCE(SUM(bet),0) b, COALESCE(SUM(payout),0) p FROM game_logs").fetchone()
    c.close()
    s=db_ticket_stats()
    avg=f"{s['avg_rating']:.2f}" if s['avg_rating'] is not None else '—'
    text_out=(f"📈 <b>Статистика</b>\n\n"
              f"👥 Пользователей: <b>{users}</b> (зарегистрировано: {reg})\n"
              f"🚫 Заблокировано: <b>{banned}</b>\n"
              f"💰 Суммарный баланс: <b>{float(total_bal):.2f}</b>\n\n"
              f"🎮 Игр сыграно: <b>{games['c']}</b>\n"
              f"Ставок всего: <b>{float(games['b'] or 0):.2f}</b>\n"
              f"Выплат всего: <b>{float(games['p'] or 0):.2f}</b>\n\n"
              f"🎧 Обращений: <b>{s['total']}</b> (открыто {s['open']}, в работе {s['accepted']}, закрыто {s['closed']})\n"
              f"⭐ Средняя оценка поддержки: <b>{avg}</b> ({s['ratings_count']})")
    await safe_edit(cq, text_out, reply_markup=admin_back_kb('menu_admin')); await cq.answer()

@router.callback_query(F.data=="adm_settings")
async def adm_settings(cq: CallbackQuery):
    if not is_owner(cq.from_user.id): await cq.answer("Только владелец", show_alert=True); return
    gchance=db_global_win_chance()
    rules_on=db_get_setting('rules_enabled','1')
    text_out=(f"⚙️ <b>Настройки бота</b>\n\n"
              f"Глобальный шанс выигрыша: <b>{gchance:.1f}%</b>\n"
              f"Правила при входе: <b>{'Вкл' if rules_on=='1' else 'Выкл'}</b>\n"
              f"Канал обязательной подписки: <b>{REQUIRED_CHANNEL or '—'}</b>\n")
    rows=[
        [InlineKeyboardButton(text="🎲 Изменить глобальный шанс", callback_data="adm_prob_global")],
        [InlineKeyboardButton(text="📜 Вкл/Выкл правила", callback_data="adm_toggle_rules")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_admin")],
    ]
    await safe_edit(cq, text_out, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)); await cq.answer()

@router.callback_query(F.data=="adm_toggle_rules")
async def adm_toggle_rules(cq: CallbackQuery):
    if not is_owner(cq.from_user.id): await cq.answer("Только владелец", show_alert=True); return
    cur=db_get_setting('rules_enabled','1')
    db_set_setting('rules_enabled', '0' if cur=='1' else '1')
    await cq.answer("Обновлено")
    await adm_settings(cq)

@router.callback_query(F.data=="adm_balance")
async def adm_balance_menu(cq: CallbackQuery):
    if not (is_owner(cq.from_user.id) or is_moderator_role(cq.from_user.id)): await cq.answer("Нет доступа", show_alert=True); return
    rows=[
        [InlineKeyboardButton(text="💰 Пополнить/списать баланс пользователю", callback_data="adm_balance_user")],
        [InlineKeyboardButton(text="📥 Активные заявки на вывод", callback_data="adm_active_withdrawals")],
        [InlineKeyboardButton(text="📥 Активные заявки на пополнение", callback_data="adm_active_deposits")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_admin")],
    ]
    await safe_edit(cq, "💰 <b>Пополнить/Вывести</b>", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cq.answer()

@router.callback_query(F.data=="adm_balance_user")
async def adm_balance_user_entry(cq: CallbackQuery, state: FSMContext):
    if not (is_owner(cq.from_user.id) or is_moderator_role(cq.from_user.id)): await cq.answer("Нет доступа", show_alert=True); return
    await state.set_state(AdminBalance.user_query)
    await state.update_data(mode="balance")
    await safe_edit(cq, "💰 Введите Telegram ID или @username пользователя:", reply_markup=admin_back_kb('adm_balance'))
    await cq.answer()

@router.callback_query(F.data=="adm_active_deposits")
async def adm_active_deposits(cq: CallbackQuery):
    if not (is_owner(cq.from_user.id) or is_moderator_role(cq.from_user.id)): await cq.answer("Нет доступа", show_alert=True); return
    c=db_conn(); rows=c.execute("SELECT * FROM deposits WHERE status='pending' ORDER BY id DESC LIMIT 25").fetchall(); c.close()
    lines=["📥 <b>Активные пополнения</b>\n"]
    kb=[]
    if not rows: lines.append("Нет активных заявок.")
    for d in rows:
        lines.append(f"#{d['id']} user <code>{d['user_id']}</code> — {float(d['amount']):.2f}")
        kb.append([InlineKeyboardButton(text=f"✅ #{d['id']}", callback_data=f"dep_ok_{d['id']}"), InlineKeyboardButton(text=f"❌ #{d['id']}", callback_data=f"dep_no_{d['id']}")])
    kb.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="adm_balance")])
    await safe_edit(cq, "\n".join(lines)[:3900], reply_markup=InlineKeyboardMarkup(inline_keyboard=kb)); await cq.answer()

@router.callback_query(F.data.startswith("dep_no_"))
async def dep_no(cq: CallbackQuery):
    if not (is_owner(cq.from_user.id) or is_moderator_role(cq.from_user.id)): await cq.answer("Нет доступа", show_alert=True); return
    did=int(cq.data.split('_')[-1]); d=db_get_deposit(did)
    if not d or d['status']!='pending': await cq.answer("Уже обработано", show_alert=True); return
    db_update_deposit_status(did,'rejected')
    await cq.answer("Отклонено")
    try: await cq.bot.send_message(int(d['user_id']), f"❌ Заявка на пополнение #{did} отклонена.")
    except Exception: pass
    await adm_active_deposits(cq)

async def main():
    logging.basicConfig(level=logging.INFO)
    if not BOT_TOKEN:
        raise RuntimeError("Укажите BOT_TOKEN в переменных окружения.")
    if not WEBAPP_URL.startswith("https://"):
        raise RuntimeError("Укажите публичный HTTPS-адрес Mini App в переменной WEBAPP_URL.")
    db_init()
    bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher(storage=MemoryStorage())
    dp.message.middleware(BanMiddleware())
    dp.callback_query.middleware(BanMiddleware())
    dp.message.middleware(LegacyFeaturesMiddleware())
    dp.callback_query.middleware(LegacyFeaturesMiddleware())
    dp.message.middleware(SubscriptionMiddleware())
    dp.callback_query.middleware(SubscriptionMiddleware())
    dp.include_router(router)
    asyncio.create_task(raffle_new_year_scheduler(bot))

    web_app = web.Application()
    web_app["bot"] = bot
    bot_identity = await bot.get_me()
    web_app["bot_username"] = bot_identity.username or ""
    web_app.router.add_get("/", lambda request: web.FileResponse(os.path.join(WEBAPP_DIR, "index.html")))
    web_app.router.add_get("/styles.css", lambda request: web.FileResponse(os.path.join(WEBAPP_DIR, "styles.css")))
    web_app.router.add_get("/app.js", lambda request: web.FileResponse(os.path.join(WEBAPP_DIR, "app.js")))
    web_app.router.add_get("/games.js", lambda request: web.FileResponse(os.path.join(WEBAPP_DIR, "games.js")))
    web_app.router.add_get("/api/state", api_state)
    web_app.router.add_post("/api/action", api_action)
    web_app.router.add_post("/api/game/start", api_game_start)
    web_app.router.add_post("/api/game/finish", api_game_finish)
    web_app.router.add_post("/api/pvp/join", api_pvp_join)
    web_app.router.add_get("/api/pvp/status", api_pvp_status)
    web_app.router.add_post("/api/pvp/cancel", api_pvp_cancel)
    web_app.router.add_post("/api/pvp/finish", api_pvp_finish)
    web_app.router.add_static("/assets", os.path.join(WEBAPP_DIR, "assets"), name="webapp-assets")
    runner = web.AppRunner(web_app)
    await runner.setup()
    web_port = int(os.getenv("WEBAPP_PORT", "8080"))
    site = web.TCPSite(runner, "0.0.0.0", web_port)
    await site.start()
    logging.info("LewinShop WebApp started on port %s", web_port)

    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
