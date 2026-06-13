#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import asyncio
import logging
import random
import string
import re
import aiosqlite
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Any

from aiogram import Bot, Dispatcher, types, F
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.client.default import DefaultBotProperties
from aiogram.utils.keyboard import InlineKeyboardBuilder, ReplyKeyboardBuilder
from aiogram.types import (
    Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton,
    ReplyKeyboardMarkup, KeyboardButton
)
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
import aiohttp

from aiogram.client.session.aiohttp import AiohttpSession
import aiohttp

# PROXY_URL = "socks5://localhost:1080"  # Этот порт мы открыли в Docker
session = AiohttpSession()

UTC = timezone.utc

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# ==================== КОНФИГ ====================

BOT_TOKEN = ""
DATABASE_PATH = "username_market.db"
ADMIN_ID = (7430466040, 5244065200)
PREMIUM_CONTACT_LINK = "https://t.me/m/IgBSdE5PZjcy"
START_IMAGE_URL = "https://i.supaimg.com/0c2f4d9e-da8c-40bb-b041-8a0269b82b97/a41ea2ca-1481-475a-a408-eb1afe3fcfaf.png"
CHANNEL_LINK = "https://t.me/Nicknamegenebot"
MAX_DAILY_GENERATIONS = 3
DEFAULT_USERNAME_LENGTH = 6

# ==================== USERNAME CHECKER ====================

class UsernameChecker:
    def __init__(self):
        self.sale_indicators = [
            'for sale', 'продается', 'price:', 'цена:', 'buy now', 'купить',
            '₽', '$', '€', 'auction', 'аукцион', 'bid', 'ставка',
            'fragment.com', 'getusername.com'
        ]
    
    async def check_telegram_availability(self, username: str) -> Dict:
        try:
            async with aiohttp.ClientSession() as session:
                url = f"https://t.me/{username}"
                async with session.get(url, timeout=10) as response:
                    html = await response.text()
                    
                    if "tgme_page_title" not in html:
                        return {'available': True, 'taken': False, 'for_sale': False, 'status': 'свободен'}
                    
                    fragment_status = await self._check_fragment(username)
                    
                    if fragment_status == 'for_sale':
                        return {'available': False, 'taken': True, 'for_sale': True, 'status': 'продаётся на Fragment'}
                    elif fragment_status == 'unknown':
                        return {'available': False, 'taken': True, 'for_sale': False, 'status': 'неизвестно'}
                    
                    is_for_sale = self._check_for_sale(html)
                    status = 'занят' if not is_for_sale else 'продаётся'
                    
                    return {'available': False, 'taken': True, 'for_sale': is_for_sale, 'status': status}
        except Exception as e:
            logger.error(f"Ошибка проверки {username}: {e}")
            return {'available': True, 'taken': False, 'for_sale': False, 'status': 'свободен'}
    
    async def _check_fragment(self, username: str) -> str:
        try:
            async with aiohttp.ClientSession() as session:
                url = f"https://fragment.com/username/{username}"
                async with session.get(url, timeout=10, headers={
                    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
                }) as response:
                    if response.status == 200:
                        html = await response.text()
                        html_lower = html.lower()
                        
                        if "auction" in html_lower or "bid" in html_lower or "place a bid" in html_lower:
                            return 'for_sale'
                        elif "not found" in html_lower or "doesn't exist" in html_lower:
                            return 'free'
                        else:
                            return 'unknown'
                    return 'unknown'
        except:
            return 'unknown'

checker = UsernameChecker()

# ==================== БАЗА ДАННЫХ ====================

async def init_db():
    async with aiosqlite.connect(DATABASE_PATH) as db:
        await db.execute('''
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                username TEXT,
                full_name TEXT,
                status TEXT DEFAULT 'Чел',
                daily_generations INTEGER DEFAULT 3,
                last_generation_reset TIMESTAMP,
                total_generations INTEGER DEFAULT 0,
                referrer_id INTEGER,
                registered_at TIMESTAMP,
                premium_until TIMESTAMP,
                seller_verified INTEGER DEFAULT 0
            )
        ''')
        
        await db.execute('''
            CREATE TABLE IF NOT EXISTS lots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                seller_id INTEGER NOT NULL,
                price_stars INTEGER,
                price_rub REAL,
                description TEXT,
                funpay_link TEXT,
                payment_type TEXT,
                is_active INTEGER DEFAULT 1,
                created_at TIMESTAMP
            )
        ''')
        
        await db.execute('''
            CREATE TABLE IF NOT EXISTS referrals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                referrer_id INTEGER NOT NULL,
                referred_id INTEGER UNIQUE NOT NULL,
                created_at TIMESTAMP
            )
        ''')
        
        await db.execute('''
            CREATE TABLE IF NOT EXISTS promocodes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT UNIQUE NOT NULL,
                reward_type TEXT NOT NULL,
                reward_value INTEGER NOT NULL,
                max_uses INTEGER DEFAULT 1,
                used_count INTEGER DEFAULT 0,
                expires_at TIMESTAMP,
                created_by INTEGER NOT NULL
            )
        ''')
        
        await db.execute('''
            CREATE TABLE IF NOT EXISTS generation_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                usernames TEXT NOT NULL,
                generated_at TIMESTAMP
            )
        ''')
        
        await db.commit()

async def get_user(db, user_id: int) -> Optional[Dict]:
    cursor = await db.execute("SELECT * FROM users WHERE id = ?", (user_id,))
    row = await cursor.fetchone()
    if row:
        columns = [description[0] for description in cursor.description]
        return dict(zip(columns, row))
    return None

async def create_user(db, user_id: int, username: str = None, full_name: str = None, referrer_id: int = None):
    now = datetime.now(UTC).isoformat()
    await db.execute(
        "INSERT INTO users (id, username, full_name, daily_generations, last_generation_reset, registered_at, referrer_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (user_id, username, full_name, MAX_DAILY_GENERATIONS, now, now, referrer_id)
    )
    await db.commit()
    
    if referrer_id:
        await db.execute(
            "INSERT INTO referrals (referrer_id, referred_id, created_at) VALUES (?, ?, ?)",
            (referrer_id, user_id, now)
        )
        await db.execute(
            "UPDATE users SET daily_generations = daily_generations + 1 WHERE id = ?",
            (referrer_id,)
        )
        await db.commit()

async def check_premium(user: Dict) -> bool:
    if user.get('premium_until'):
        premium_until = datetime.fromisoformat(user['premium_until'])
        if premium_until > datetime.now(UTC):
            return True
    return False

async def reset_daily_generations():
    async with aiosqlite.connect(DATABASE_PATH) as db:
        await db.execute("UPDATE users SET daily_generations = ?", (MAX_DAILY_GENERATIONS,))
        await db.commit()
        logger.info("Daily generations reset")

# ==================== FSM ====================

class CreateLotState(StatesGroup):
    waiting_username = State()
    waiting_price = State()
    waiting_payment_type = State()
    waiting_funpay_link = State()
    waiting_description = State()

class GenerationSettingsState(StatesGroup):
    waiting_length = State()
    waiting_prefix = State()
    waiting_suffix = State()

class AdminState(StatesGroup):
    waiting_user_id = State()
    waiting_generations_count = State()
    waiting_status_name = State()
    waiting_status_days = State()
    waiting_promo_data = State()
    waiting_broadcast = State()

class PromoState(StatesGroup):
    waiting_code = State()

# ==================== КЛАВИАТУРЫ ====================

def get_main_keyboard() -> ReplyKeyboardMarkup:
    builder = ReplyKeyboardBuilder()
    builder.row(KeyboardButton(text="🎲 Генерация"), KeyboardButton(text="🛒 Маркет"))
    builder.row(KeyboardButton(text="👤 Профиль"), KeyboardButton(text="⭐ Premium"))
    builder.row(KeyboardButton(text="ℹ️ О боте"))
    builder.row(KeyboardButton(text="👑 Админ"))
    return builder.as_markup(resize_keyboard=True)

def get_generation_keyboard(is_premium: bool = False) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="⚡ Сгенерировать", callback_data="gen_now")
    if is_premium:
        builder.button(text="⚙️ Настройки", callback_data="gen_settings")
    builder.button(text="◀️ Назад", callback_data="back_menu")
    builder.adjust(1)
    return builder.as_markup()

def get_settings_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="📏 Длина", callback_data="set_length")
    builder.button(text="🔤 Префикс", callback_data="set_prefix")
    builder.button(text="📎 Суффикс", callback_data="set_suffix")
    builder.button(text="🔢 Цифры", callback_data="set_digits")
    builder.button(text="◀️ Назад", callback_data="back_gen")
    builder.adjust(2)
    return builder.as_markup()

def get_admin_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="📊 Выдать генерации", callback_data="admin_give")
    builder.button(text="📉 Забрать генерации", callback_data="admin_take")
    builder.button(text="👑 Выдать статус", callback_data="admin_status")
    builder.button(text="⭐ Выдать Premium", callback_data="admin_premium")
    builder.button(text="🎁 Создать промокод", callback_data="admin_promo")
    builder.button(text="📢 Рассылка", callback_data="admin_broadcast")
    builder.button(text="📊 Статистика", callback_data="admin_stats")
    builder.button(text="◀️ Назад", callback_data="back_menu")
    builder.adjust(2)
    return builder.as_markup()

# ==================== ГЕНЕРАТОР ====================

user_settings = {}

class UsernameGenerator:
    @staticmethod
    def generate(length: int = 6, use_digits: bool = False, prefix: str = "", suffix: str = "") -> str:
        chars = string.ascii_lowercase
        if use_digits:
            chars += string.digits
        name = ''.join(random.choices(chars, k=length))
        return (prefix + name + suffix).lower()
    
    @staticmethod
    async def generate_and_check(count: int = 10, length: int = 6, use_digits: bool = False, prefix: str = "", suffix: str = ""):
        usernames = [UsernameGenerator.generate(length, use_digits, prefix, suffix) for _ in range(count)]
        results = []
        for uname in usernames:
            result = await checker.check_telegram_availability(uname)
            results.append({"username": uname, **result})
        return results

# ==================== БОТ ====================

bot = Bot(token=BOT_TOKEN, session=session, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
storage = MemoryStorage()
dp = Dispatcher(storage=storage)

# ==================== ХЕНДЛЕРЫ ====================

@dp.message(Command("start"))
async def cmd_start(message: Message, command: CommandObject):
    user_id = message.from_user.id
    ref = None
    if command.args and command.args.startswith("ref_"):
        try:
            ref = int(command.args.split("_")[1])
            if ref == user_id:
                ref = None
        except:
            pass
    
    async with aiosqlite.connect(DATABASE_PATH) as db:
        user = await get_user(db, user_id)
        if not user:
            await create_user(db, user_id, message.from_user.username, message.from_user.full_name, ref)
    
    await message.answer_photo(
        photo=START_IMAGE_URL,
        caption="<b>✨ Добро пожаловать в Username Market!</b>\n\nЗдесь можно генерировать и продавать Telegram Username.",
        reply_markup=get_main_keyboard()
    )

@dp.message(lambda m: m.text == "🎲 Генерация")
async def gen_menu(message: Message):
    async with aiosqlite.connect(DATABASE_PATH) as db:
        user = await get_user(db, message.from_user.id)
        premium = await check_premium(user)
    await message.answer("<b>🎲 Генератор Username</b>", reply_markup=get_generation_keyboard(premium))

@dp.callback_query(F.data == "gen_now")
async def generate(callback: CallbackQuery):
    async with aiosqlite.connect(DATABASE_PATH) as db:
        user = await get_user(db, callback.from_user.id)
        premium = await check_premium(user)
        
        if not premium and user['daily_generations'] <= 0:
            await callback.answer("❌ Нет генераций! Купи Premium или приведи друга!", show_alert=True)
            return
            
        settings = user_settings.get(callback.from_user.id, {"length": 6, "use_digits": False, "prefix": "", "suffix": ""})
        results = await UsernameGenerator.generate_and_check(
            count=10, length=settings["length"], use_digits=settings["use_digits"],
            prefix=settings["prefix"], suffix=settings["suffix"]
        )
        
        available = [r for r in results if r["available"]]
        selected = available[:3] if len(available) >= 3 else results[:3]
        
        text = "<b>🎲 Результаты генерации:</b>\n\n"
        for r in selected:
            status_emoji = "✅" if r["available"] else "❌"
            status_text = r.get("status", "занят")
            text += f"@{r['username']} — {status_emoji} {status_text}\n"
        
        if not premium:
            await db.execute("UPDATE users SET daily_generations = daily_generations - 1 WHERE id = ?", (callback.from_user.id,))
            await db.commit()
            
        await callback.message.edit_text(text, reply_markup=get_generation_keyboard(premium))
    await callback.answer()

@dp.callback_query(F.data == "gen_settings")
async def settings_menu(callback: CallbackQuery):
    await callback.message.edit_text("<b>⚙️ Настройки генератора</b>", reply_markup=get_settings_keyboard())

@dp.callback_query(F.data == "set_digits")
async def toggle_digits(callback: CallbackQuery):
    s = user_settings.get(callback.from_user.id, {"length": 6, "use_digits": False, "prefix": "", "suffix": ""})
    s["use_digits"] = not s["use_digits"]
    user_settings[callback.from_user.id] = s
    await callback.answer(f"Цифры: {'✅' if s['use_digits'] else '❌'}")

@dp.callback_query(F.data == "set_length")
async def set_length(callback: CallbackQuery, state: FSMContext):
    await state.set_state(GenerationSettingsState.waiting_length)
    await callback.message.edit_text("Введите длину username (4-15):", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ Назад", callback_data="back_gen")]]))

@dp.message(GenerationSettingsState.waiting_length)
async def save_length(message: Message, state: FSMContext):
    try:
        length = int(message.text.strip())
        if 4 <= length <= 15:
            s = user_settings.get(message.from_user.id, {"length": 6, "use_digits": False, "prefix": "", "suffix": ""})
            s["length"] = length
            user_settings[message.from_user.id] = s
            await message.answer(f"✅ Длина установлена: {length}")
        else:
            await message.answer("❌ От 4 до 15")
    except:
        await message.answer("❌ Введи число")
    await state.clear()

@dp.callback_query(F.data == "set_prefix")
async def set_prefix(callback: CallbackQuery, state: FSMContext):
    await state.set_state(GenerationSettingsState.waiting_prefix)
    await callback.message.edit_text("Введите префикс (только латиница):")

@dp.message(GenerationSettingsState.waiting_prefix)
async def save_prefix(message: Message, state: FSMContext):
    prefix = message.text.strip().lower()
    if re.match(r'^[a-z0-9_]*$', prefix) and len(prefix) <= 10:
        s = user_settings.get(message.from_user.id, {"length": 6, "use_digits": False, "prefix": "", "suffix": ""})
        s["prefix"] = prefix
        user_settings[message.from_user.id] = s
        await message.answer(f"✅ Префикс: {prefix}")
    else:
        await message.answer("❌ Только латиница, цифры, _, до 10 символов")
    await state.clear()

@dp.callback_query(F.data == "set_suffix")
async def set_suffix(callback: CallbackQuery, state: FSMContext):
    await state.set_state(GenerationSettingsState.waiting_suffix)
    await callback.message.edit_text("Введите суффикс:")

@dp.message(GenerationSettingsState.waiting_suffix)
async def save_suffix(message: Message, state: FSMContext):
    suffix = message.text.strip().lower()
    if re.match(r'^[a-z0-9_]*$', suffix) and len(suffix) <= 10:
        s = user_settings.get(message.from_user.id, {"length": 6, "use_digits": False, "prefix": "", "suffix": ""})
        s["suffix"] = suffix
        user_settings[message.from_user.id] = s
        await message.answer(f"✅ Суффикс: {suffix}")
    else:
        await message.answer("❌ Только латиница, цифры, _")
    await state.clear()

@dp.callback_query(F.data == "back_gen")
async def back_gen(callback: CallbackQuery):
    async with aiosqlite.connect(DATABASE_PATH) as db:
        user = await get_user(db, callback.from_user.id)
        premium = await check_premium(user)
    await callback.message.edit_text("<b>🎲 Генератор</b>", reply_markup=get_generation_keyboard(premium))

@dp.message(lambda m: m.text == "🛒 Маркет")
async def market_menu(message: Message):
    async with aiosqlite.connect(DATABASE_PATH) as db:
        cursor = await db.execute("SELECT * FROM lots WHERE is_active = 1 ORDER BY created_at DESC")
        lots = await cursor.fetchall()
    
    # Кнопки меню
    menu_builder = InlineKeyboardBuilder()
    menu_builder.button(text="📦 Выставить лот", callback_data="market_create")
    menu_builder.button(text="📋 Мои лоты", callback_data="market_my")
    menu_builder.button(text="◀️ Назад", callback_data="back_menu")
    menu_builder.adjust(1)
    
    if not lots:
        await message.answer(
            "<b>🛒 Маркет пуст</b>\n\nВыстави свой первый лот!", 
            reply_markup=menu_builder.as_markup()
        )
        return
    
    # Отправляем каждый лот
    for lot in lots:
        payment_type = lot[7]
        if payment_type == "stars":
            price_text = f"{lot[3]} ⭐"
            button = InlineKeyboardButton(text="⭐ Купить за Stars", callback_data=f"buy_stars_{lot[0]}")
            kb = InlineKeyboardMarkup(inline_keyboard=[[button]])
        else:
            price_text = f"{lot[4]} ₽"
            if lot[6]:
                button = InlineKeyboardButton(text="🔗 Купить на FunPay", url=lot[6])
                kb = InlineKeyboardMarkup(inline_keyboard=[[button]])
            else:
                kb = None
        
        desc = f"\n📝 {lot[5]}" if lot[5] else ""
        
        text = (
            f"<b>@{lot[1]}</b>\n"
            f"💰 Цена: {price_text}{desc}\n"
            f"👤 Продавец: ID {lot[2]}"
        )
        
        if lot == lots[0]:
            # Для первого лота добавляем кнопки меню
            if kb:
                new_kb = InlineKeyboardMarkup(inline_keyboard=kb.inline_keyboard + [menu_builder.buttons])
                await message.answer(text, reply_markup=new_kb)
            else:
                await message.answer(text, reply_markup=menu_builder.as_markup())
        else:
            if kb:
                await message.answer(text, reply_markup=kb)
            else:
                await message.answer(text)

@dp.callback_query(F.data == "market_create")
async def start_create_lot(callback: CallbackQuery, state: FSMContext):
    await state.set_state(CreateLotState.waiting_username)
    await callback.message.answer(
        "<b>📦 Создание лота - шаг 1/4</b>\n\nВведите username (без @):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ Отмена", callback_data="back_menu")]])
    )
    await callback.answer()

@dp.message(CreateLotState.waiting_username)
async def lot_username(message: Message, state: FSMContext):
    username = message.text.strip().lower().replace("@", "")
    if not re.match(r'^[a-z][a-z0-9_]{3,31}$', username):
        await message.answer("❌ Неверный формат username (латиница, цифры, _, от 4 до 32 символов)")
        return
    # Проверка username УБРАНА
    await state.update_data(username=username)
    await state.set_state(CreateLotState.waiting_payment_type)
    
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⭐ Telegram Stars", callback_data="pay_stars")],
        [InlineKeyboardButton(text="🔗 FunPay", callback_data="pay_funpay")]
    ])
    await message.answer("Выберите способ оплаты:", reply_markup=kb)

@dp.callback_query(F.data == "pay_stars")
async def pay_stars(callback: CallbackQuery, state: FSMContext):
    await state.update_data(payment_type="stars")
    await state.set_state(CreateLotState.waiting_price)
    await callback.message.edit_text("Введите цену в Telegram Stars (целое число от 1 до 10000):")

@dp.callback_query(F.data == "pay_funpay")
async def pay_funpay(callback: CallbackQuery, state: FSMContext):
    await state.update_data(payment_type="funpay")
    await state.set_state(CreateLotState.waiting_funpay_link)
    await callback.message.edit_text("Введите ссылку на лот в FunPay:")

@dp.message(CreateLotState.waiting_funpay_link)
async def funpay_link(message: Message, state: FSMContext):
    link = message.text.strip()
    if not link.startswith("http"):
        await message.answer("❌ Введите корректную ссылку (начинается с http:// или https://)")
        return
    await state.update_data(funpay_link=link)
    await state.set_state(CreateLotState.waiting_price)
    await message.answer("Введите цену в рублях (число от 10 до 100000):")

@dp.message(CreateLotState.waiting_price)
async def lot_price(message: Message, state: FSMContext):
    try:
        price = float(message.text.strip())
        data = await state.get_data()
        
        if data.get("payment_type") == "stars":
            if price < 1 or price > 10000 or price != int(price):
                await message.answer("❌ Для Stars введите целое число от 1 до 10000")
                return
            price = int(price)
            await state.update_data(price_stars=price, price_rub=None)
        else:
            if price < 10 or price > 100000:
                await message.answer("❌ Для FunPay введите число от 10 до 100000 рублей")
                return
            await state.update_data(price_rub=price, price_stars=None)
        
        await state.set_state(CreateLotState.waiting_description)
        await message.answer("Введите описание лота (до 200 символов) или '-' для пропуска:")
    except ValueError:
        await message.answer("❌ Введите число!")

@dp.message(CreateLotState.waiting_description)
async def lot_description(message: Message, state: FSMContext):
    desc = message.text.strip()
    if desc == "-":
        desc = ""
    if len(desc) > 200:
        await message.answer("❌ Описание слишком длинное (макс 200 символов)")
        return
        
    data = await state.get_data()
    
    async with aiosqlite.connect(DATABASE_PATH) as db:
        await db.execute(
            """INSERT INTO lots (username, seller_id, price_stars, price_rub, description, funpay_link, payment_type, created_at, is_active) 
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)""",
            (data['username'], message.from_user.id, data.get('price_stars'), data.get('price_rub'), 
             desc, data.get('funpay_link'), data['payment_type'], datetime.now(UTC).isoformat())
        )
        await db.commit()
    
    await state.clear()
    await message.answer("✅ Лот успешно создан!", reply_markup=get_main_keyboard())

@dp.callback_query(F.data == "market_my")
async def my_lots(callback: CallbackQuery):
    async with aiosqlite.connect(DATABASE_PATH) as db:
        cursor = await db.execute("SELECT * FROM lots WHERE seller_id = ? AND is_active = 1", (callback.from_user.id,))
        lots = await cursor.fetchall()
        
    if not lots:
        await callback.answer("У вас нет активных лотов", show_alert=True)
        return
    
    for lot in lots:
        if lot[7] == "stars":
            price_text = f"{lot[3]} ⭐"
        else:
            price_text = f"{lot[4]} ₽"
        
        text = (
            f"<b>@{lot[1]}</b>\n"
            f"💰 Цена: {price_text}\n"
            f"📝 {lot[5] if lot[5] else 'без описания'}\n"
            f"🆔 ID: {lot[0]}"
        )
        
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🗑 Удалить", callback_data=f"delete_lot_{lot[0]}")]
        ])
        await callback.message.answer(text, reply_markup=kb)
    
    await callback.answer()

@dp.callback_query(F.data.startswith("delete_lot_"))
async def delete_lot(callback: CallbackQuery):
    lot_id = int(callback.data.split("_")[2])
    async with aiosqlite.connect(DATABASE_PATH) as db:
        await db.execute("UPDATE lots SET is_active = 0 WHERE id = ?", (lot_id,))
        await db.commit()
    await callback.answer("Лот удален")
    await callback.message.delete()

@dp.callback_query(F.data.startswith("buy_stars_"))
async def buy_with_stars(callback: CallbackQuery):
    lot_id = int(callback.data.split("_")[2])
    async with aiosqlite.connect(DATABASE_PATH) as db:
        cursor = await db.execute("SELECT seller_id, username, price_stars FROM lots WHERE id = ? AND is_active = 1", (lot_id,))
        lot = await cursor.fetchone()
        if lot:
            seller = await get_user(db, lot[0])
            seller_name = f"@{seller['username']}" if seller and seller.get('username') else f"ID {lot[0]}"
            await callback.message.answer(
                f"⭐ <b>Покупка username @{lot[1]}</b>\n\n"
                f"💰 Цена: {lot[2]} Stars\n"
                f"👤 Продавец: {seller_name}\n\n"
                f"<i>Свяжитесь с продавцом для совершения сделки!</i>"
            )
        else:
            await callback.answer("Лот уже продан или удален", show_alert=True)
    await callback.answer()

@dp.message(lambda m: m.text == "👤 Профиль")
async def profile(message: Message):
    async with aiosqlite.connect(DATABASE_PATH) as db:
        user = await get_user(db, message.from_user.id)
        cursor = await db.execute("SELECT COUNT(*) FROM referrals WHERE referrer_id = ?", (message.from_user.id,))
        ref_count = (await cursor.fetchone())[0]
        premium = await check_premium(user)
        
    premium_text = "✅" if premium else "❌"
    if user.get('premium_until'):
        until = datetime.fromisoformat(user['premium_until'])
        days_left = (until - datetime.now(UTC)).days
        premium_text += f" (до {until.strftime('%d.%m.%Y')}, {days_left} дн.)"
    
    text = f"<b>👤 Профиль</b>\n\n🆔 ID: {user['id']}\n🏆 Статус: {user['status']}\n⭐ Premium: {premium_text}\n🎲 Генераций: {user['daily_generations']}/{MAX_DAILY_GENERATIONS}\n👥 Рефералов: {ref_count}"
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👥 Реферальная ссылка", callback_data="ref_link")],
        [InlineKeyboardButton(text="🎁 Активировать промокод", callback_data="activate_promo")]
    ])
    await message.answer(text, reply_markup=kb)

@dp.callback_query(F.data == "ref_link")
async def ref_link(callback: CallbackQuery):
    link = f"https://t.me/{(await bot.get_me()).username}?start=ref_{callback.from_user.id}"
    await callback.message.answer(f"Ваша реферальная ссылка:\n<code>{link}</code>\n\nЗа каждого приглашенного друга вы получаете +1 генерацию!")

@dp.callback_query(F.data == "activate_promo")
async def promo_start(callback: CallbackQuery, state: FSMContext):
    await state.set_state(PromoState.waiting_code)
    await callback.message.answer("Введите промокод:")

@dp.message(PromoState.waiting_code)
async def activate_promo(message: Message, state: FSMContext):
    code = message.text.strip().upper()
    async with aiosqlite.connect(DATABASE_PATH) as db:
        cursor = await db.execute("SELECT * FROM promocodes WHERE code = ?", (code,))
        promo = await cursor.fetchone()
        if not promo:
            await message.answer("❌ Неверный промокод")
            await state.clear()
            return
        if promo[5] >= promo[4]:
            await message.answer("❌ Промокод уже использован максимальное количество раз")
            await state.clear()
            return
        if promo[6] and datetime.fromisoformat(promo[6]) < datetime.now(UTC):
            await message.answer("❌ Промокод просрочен")
            await state.clear()
            return
            
        if promo[2] == "generations":
            await db.execute("UPDATE users SET daily_generations = daily_generations + ? WHERE id = ?", (promo[3], message.from_user.id))
            await message.answer(f"✅ +{promo[3]} генераций!")
        elif promo[2] == "premium":
            until = datetime.now(UTC) + timedelta(days=promo[3])
            await db.execute("UPDATE users SET premium_until = ?, status = 'Premium' WHERE id = ?", (until.isoformat(), message.from_user.id))
            await message.answer(f"✅ +{promo[3]} дней Premium!")
        elif promo[2] == "status":
            await db.execute("UPDATE users SET status = ? WHERE id = ?", (promo[3], message.from_user.id))
            await message.answer(f"✅ Статус изменён на {promo[3]}!")
            
        await db.execute("UPDATE promocodes SET used_count = used_count + 1 WHERE code = ?", (code,))
        await db.commit()
    await state.clear()

@dp.message(lambda m: m.text == "⭐ Premium")
async def premium_buy(message: Message):
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⭐ Купить за 15 Stars", url=PREMIUM_CONTACT_LINK)]])
    await message.answer(
        "<b>⭐ Premium подписка</b>\n\n"
        "Стоимость: <b>15 Telegram Stars</b>\n"
        "Срок: <b>7 дней</b>\n\n"
        "<i>Преимущества Premium:</i>\n"
        "• ♾️ Безлимитные генерации\n"
        "• ⚙️ Настройки генератора\n"
        "• 👑 Приоритетная поддержка",
        reply_markup=kb
    )

@dp.message(lambda m: m.text == "ℹ️ О боте")
async def about(message: Message):
    await message.answer(
        f"<b>ℹ️ О боте</b>\n\n"
        f"🤖 <b>Username Market Bot</b>\n"
        f"📢 Канал: {CHANNEL_LINK}\n\n"
        f"<i>Генерация и продажа Telegram Username</i>"
    )

@dp.message(lambda m: m.text == "👑 Админ")
async def admin_panel(message: Message):
    if message.from_user.id not in ADMIN_ID:
        await message.answer("⛔ Доступ запрещен")
        return
    await message.answer("<b>👑 Админ панель</b>", reply_markup=get_admin_keyboard())

@dp.callback_query(F.data.startswith("admin_"))
async def admin_actions(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id not in ADMIN_ID:
        await callback.answer("⛔")
        return
        
    action = callback.data.split("_")[1]
    
    if action == "give":
        await state.set_state(AdminState.waiting_user_id)
        await state.update_data(admin_action="give")
        await callback.message.answer("Введите ID пользователя для выдачи генераций:")
    elif action == "take":
        await state.set_state(AdminState.waiting_user_id)
        await state.update_data(admin_action="take")
        await callback.message.answer("Введите ID пользователя для забирания генераций:")
    elif action == "status":
        await state.set_state(AdminState.waiting_user_id)
        await state.update_data(admin_action="status")
        await callback.message.answer("Введите ID пользователя для выдачи статуса:")
    elif action == "premium":
        await state.set_state(AdminState.waiting_user_id)
        await state.update_data(admin_action="premium")
        await callback.message.answer("Введите ID пользователя для выдачи Premium:")
    elif action == "promo":
        await state.set_state(AdminState.waiting_promo_data)
        await callback.message.answer(
            "Формат: НАЗВАНИЕ|ТИП|ЗНАЧЕНИЕ|ЛИМИТ|ДНЕЙ\n\n"
            "Типы: generations, premium, status\n\n"
            "Примеры:\n"
            "HELLO|generations|3|100|30\n"
            "PREMIUM7|premium|7|50|0\n"
            "MODER|status|Модератор|1|7"
        )
    elif action == "broadcast":
        await state.set_state(AdminState.waiting_broadcast)
        await callback.message.answer("Введите текст рассылки:")
    elif action == "stats":
        async with aiosqlite.connect(DATABASE_PATH) as db:
            cursor = await db.execute("SELECT COUNT(*) FROM users")
            users = (await cursor.fetchone())[0]
            cursor = await db.execute("SELECT COUNT(*) FROM lots WHERE is_active=1")
            lots = (await cursor.fetchone())[0]
            cursor = await db.execute("SELECT COUNT(*) FROM promocodes")
            promos = (await cursor.fetchone())[0]
            await callback.message.answer(
                f"<b>📊 Статистика бота</b>\n\n"
                f"👥 Пользователей: {users}\n"
                f"📦 Активных лотов: {lots}\n"
                f"🎁 Промокодов: {promos}"
            )
    await callback.answer()

@dp.message(AdminState.waiting_user_id)
async def admin_user_id(message: Message, state: FSMContext):
    data = await state.get_data()
    action = data.get("admin_action")
    try:
        target = int(message.text.strip())
    except:
        await message.answer("❌ Введите ID (число)")
        return
        
    if action in ["give", "take"]:
        await state.update_data(target=target)
        await state.set_state(AdminState.waiting_generations_count)
        await message.answer("Введите количество генераций:")
    elif action == "status":
        await state.update_data(target=target)
        await state.set_state(AdminState.waiting_status_name)
        await message.answer("Введите название статуса (Premium, Модератор, Чел, Проверенный продавец):")
    elif action == "premium":
        await state.update_data(target=target)
        await state.set_state(AdminState.waiting_status_days)
        await message.answer("Введите количество дней Premium:")

@dp.message(AdminState.waiting_generations_count)
async def admin_gens(message: Message, state: FSMContext):
    data = await state.get_data()
    action = data.get("admin_action")
    target = data.get("target")
    try:
        count = int(message.text.strip())
        if count < 0:
            raise ValueError
    except:
        await message.answer("❌ Введите положительное число")
        return
        
    async with aiosqlite.connect(DATABASE_PATH) as db:
        if action == "give":
            await db.execute("UPDATE users SET daily_generations = daily_generations + ? WHERE id = ?", (count, target))
            await message.answer(f"✅ Выдано {count} генераций пользователю {target}")
        else:
            await db.execute("UPDATE users SET daily_generations = max(0, daily_generations - ?) WHERE id = ?", (count, target))
            await message.answer(f"✅ Забрано {count} генераций у пользователя {target}")
        await db.commit()
    await state.clear()

@dp.message(AdminState.waiting_status_name)
async def admin_status_name(message: Message, state: FSMContext):
    data = await state.get_data()
    target = data.get("target")
    status_name = message.text.strip()
    
    async with aiosqlite.connect(DATABASE_PATH) as db:
        await db.execute("UPDATE users SET status = ? WHERE id = ?", (status_name, target))
        await db.commit()
    await message.answer(f"✅ Статус '{status_name}' выдан пользователю {target}")
    await state.clear()

@dp.message(AdminState.waiting_status_days)
async def admin_premium(message: Message, state: FSMContext):
    data = await state.get_data()
    target = data.get("target")
    try:
        days = int(message.text.strip())
        if days < 1:
            raise ValueError
        until = datetime.now(UTC) + timedelta(days=days)
        async with aiosqlite.connect(DATABASE_PATH) as db:
            await db.execute("UPDATE users SET premium_until = ?, status = 'Premium' WHERE id = ?", (until.isoformat(), target))
            await db.commit()
        await message.answer(f"✅ Premium выдан на {days} дней пользователю {target}")
    except:
        await message.answer("❌ Введите положительное число")
    await state.clear()

@dp.message(AdminState.waiting_promo_data)
async def admin_create_promo(message: Message, state: FSMContext):
    try:
        parts = message.text.strip().split("|")
        if len(parts) != 5:
            raise ValueError
        code, rtype, value, max_uses, days = parts
        expires = datetime.now(UTC) + timedelta(days=int(days)) if int(days) > 0 else None
        async with aiosqlite.connect(DATABASE_PATH) as db:
            await db.execute(
                "INSERT INTO promocodes (code, reward_type, reward_value, max_uses, expires_at, created_by) VALUES (?, ?, ?, ?, ?, ?)",
                (code.upper(), rtype, int(value), int(max_uses), expires.isoformat() if expires else None, message.from_user.id)
            )
            await db.commit()
        await message.answer(f"✅ Промокод {code} создан!")
    except Exception as e:
        await message.answer(f"❌ Ошибка: {e}\nИспользуй формат: НАЗВАНИЕ|ТИП|ЗНАЧЕНИЕ|ЛИМИТ|ДНЕЙ")
    await state.clear()

@dp.message(AdminState.waiting_broadcast)
async def admin_broadcast(message: Message, state: FSMContext):
    text = message.text
    async with aiosqlite.connect(DATABASE_PATH) as db:
        cursor = await db.execute("SELECT id FROM users")
        users = await cursor.fetchall()
    
    status_msg = await message.answer("🔄 Начинаю рассылку...")
    sent = 0
    failed = 0
    
    for user in users:
        try:
            await bot.send_message(user[0], text, parse_mode=ParseMode.HTML)
            sent += 1
            await asyncio.sleep(0.05)
        except:
            failed += 1
        
        if sent % 10 == 0:
            await status_msg.edit_text(f"🔄 Рассылка... Отправлено: {sent}/{len(users)}")
    
    await status_msg.edit_text(f"✅ Рассылка завершена!\n📨 Отправлено: {sent}\n❌ Ошибок: {failed}")
    await state.clear()

@dp.callback_query(F.data == "back_menu")
async def back_menu(callback: CallbackQuery):
    await callback.message.delete()
    await callback.message.answer("🏠 Главное меню", reply_markup=get_main_keyboard())

# ==================== ЗАПУСК ====================

async def main():
    await init_db()
    scheduler = AsyncIOScheduler(timezone="UTC")
    scheduler.add_job(reset_daily_generations, IntervalTrigger(hours=24))
    scheduler.start()
    logger.info("Бот запущен!")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
