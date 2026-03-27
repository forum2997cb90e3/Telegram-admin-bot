import telebot
import asyncpg
import asyncio
from telebot import types
from datetime import datetime
import os

TOKEN = os.environ.get("TELEGRAM_TOKEN")
bot = telebot.TeleBot(TOKEN)

nodostup = "⛔ Ваш уровень роли не позволяет выполнить данную команду"

ADMIN_LEVELS = {
    0: "Пользователь",
    1: "Хелпер",
    2: "Старший хелпер",
    3: "Модератор",
    4: "Администратор",
    5: "Создатель"
}

OWNERS_IDS = [8617037882]

# Переменная для подключения к БД
db_pool = None

# ========== ФУНКЦИИ РАБОТЫ С БАЗОЙ ДАННЫХ ==========

async def init_db():
    global db_pool
    # Получаем строку подключения из переменных окружения Render
    database_url = os.environ.get("DATABASE_URL")
    db_pool = await asyncpg.create_pool(database_url)
    
    async with db_pool.acquire() as conn:
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id BIGINT PRIMARY KEY,
                username TEXT,
                lvl INTEGER DEFAULT 0
            )
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS admin_logs (
                id SERIAL PRIMARY KEY,
                admin_id BIGINT,
                action TEXT,
                target_id BIGINT,
                time TIMESTAMP DEFAULT NOW()
            )
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS bans (
                user_id BIGINT PRIMARY KEY,
                reason TEXT
            )
        """)

async def get_user(user_id):
    async with db_pool.acquire() as conn:
        return await conn.fetchrow("SELECT * FROM users WHERE user_id = $1", user_id)

async def add_user(user_id, username):
    async with db_pool.acquire() as conn:
        user = await conn.fetchrow("SELECT 1 FROM users WHERE user_id = $1", user_id)
        is_new = False
        if not user:
            await conn.execute(
                "INSERT INTO users (user_id, username, lvl) VALUES ($1, $2, $3)",
                user_id, username, 0
            )
            is_new = True
        else:
            await conn.execute(
                "UPDATE users SET username = $1 WHERE user_id = $2",
                username, user_id
            )
    
    if is_new:
        for owner in OWNERS_IDS:
            try:
                bot.send_message(
                    owner,
                    f"👤 <b>Новый пользователь</b>\n\n"
                    f"🆔 ID: <code>{user_id}</code>\n"
                    f"📛 Username: @{username}",
                    parse_mode="HTML"
                )
            except:
                pass
    return is_new

async def get_lvl(user_id):
    if user_id in OWNERS_IDS:
        return 5
    async with db_pool.acquire() as conn:
        result = await conn.fetchval("SELECT lvl FROM users WHERE user_id = $1", user_id)
        return result if result else 0

async def has_access(user_id, lvl):
    return await get_lvl(user_id) >= lvl

async def log_action(admin_id, action, target_id):
    async with db_pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO admin_logs (admin_id, action, target_id) VALUES ($1, $2, $3)",
            admin_id, action, target_id
        )

async def is_banned(user_id):
    async with db_pool.acquire() as conn:
        return await conn.fetchval("SELECT 1 FROM bans WHERE user_id = $1", user_id) is not None

async def get_ban_reason(user_id):
    async with db_pool.acquire() as conn:
        reason = await conn.fetchval("SELECT reason FROM bans WHERE user_id = $1", user_id)
        return reason if reason else "Не указана"

async def ban_user_db(user_id, reason):
    async with db_pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO bans (user_id, reason) VALUES ($1, $2) ON CONFLICT (user_id) DO UPDATE SET reason = $2",
            user_id, reason
        )

async def unban_user_db(user_id):
    async with db_pool.acquire() as conn:
        await conn.execute("DELETE FROM bans WHERE user_id = $1", user_id)

async def set_lvl(user_id, lvl):
    async with db_pool.acquire() as conn:
        await conn.execute("UPDATE users SET lvl = $1 WHERE user_id = $2", lvl, user_id)

# ========== ОБРАБОТЧИКИ КОМАНД ==========

def main_menu():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.add("👤 Профиль")
    return kb

@bot.message_handler(commands=["start"])
def start(message):
    user_id = message.from_user.id
    username = message.from_user.username or "none"
    
    if asyncio.run(is_banned(user_id)):
        reason = asyncio.run(get_ban_reason(user_id))
        return bot.send_message(
            message.chat.id,
            f"⛔ Доступ ограничен\nПричина: {reason}"
        )
    
    asyncio.run(add_user(user_id, username))
    
    bot.send_message(
        message.chat.id,
        "👋 Приветствую тебя, чтобы пользоваться мной используй кнопки и команды /help",
        reply_markup=main_menu()
    )

@bot.message_handler(func=lambda m: m.text == "👤 Профиль")
def profile(message):
    if asyncio.run(is_banned(message.from_user.id)):
        reason = asyncio.run(get_ban_reason(message.from_user.id))
        return bot.send_message(
            message.chat.id,
            f"Доступ ограничен\nПричина: {reason}"
        )
    
    asyncio.run(add_user(message.from_user.id, message.from_user.username or "none"))
    lvl = asyncio.run(get_lvl(message.from_user.id))
    
    bot.send_message(
        message.chat.id,
        f"Ваш статус: {ADMIN_LEVELS[lvl]}"
    )

@bot.message_handler(commands=["ban"])
def ban(message):
    user_id = message.from_user.id
    if not asyncio.run(has_access(user_id, 3)):
        return bot.send_message(message.chat.id, nodostup)
    
    args = message.text.split()
    if len(args) < 3:
        return bot.send_message(message.chat.id, "❌ Использование: /ban id Причина")
    
    try:
        target = int(args[1])
    except:
        return bot.send_message(message.chat.id, "❌ Неверный id")
    
    reason = " ".join(args[2:])
    
    admin_lvl = asyncio.run(get_lvl(user_id))
    target_lvl = asyncio.run(get_lvl(target))
    
    if admin_lvl < 5 and target_lvl > 0:
        return bot.send_message(message.chat.id, "⛔ Можно банить только пользователей")
    if target_lvl >= admin_lvl:
        return bot.send_message(message.chat.id, "⛔ Нельзя банить равных или выше")
    
    asyncio.run(ban_user_db(target, reason))
    asyncio.run(log_action(user_id, f"Бан ({reason})", target))
    
    try:
        bot.send_message(
            target,
            f"🔨 <b>Вы были заблокированы</b>\n\n"
            f"👮 Администратор: <code>{user_id}</code>\n"
            f"📄 Причина: <i>{reason}</i>",
            parse_mode="HTML"
        )
    except:
        pass
    
    bot.send_message(message.chat.id, "✅ Бан выдан успешно")

@bot.message_handler(commands=["unban"])
def unban(message):
    user_id = message.from_user.id
    if not asyncio.run(has_access(user_id, 2)):
        return bot.send_message(message.chat.id, nodostup)
    
    args = message.text.split()
    if len(args) < 2:
        return bot.send_message(message.chat.id, "❌ Использование: /unban id")
    
    try:
        target = int(args[1])
    except:
        return bot.send_message(message.chat.id, "❌ Неверный id")
    
    asyncio.run(unban_user_db(target))
    asyncio.run(log_action(user_id, "Разбан", target))
    
    try:
        bot.send_message(
            target,
            "✅ <b>Вы были разблокированы</b>\n\n🎉 Доступ восстановлен",
            parse_mode="HTML"
        )
    except:
        pass
    
    bot.send_message(message.chat.id, "✅ Разбан прошел успешно")

@bot.message_handler(commands=["makeadmin"])
def makeadmin(message):
    user_id = message.from_user.id
    if not asyncio.run(has_access(user_id, 4)):
        return bot.send_message(message.chat.id, nodostup)
    
    args = message.text.split()
    if len(args) < 3:
        return bot.send_message(message.chat.id, "❌ Использование: /makeadmin id lvl")
    
    try:
        target = int(args[1])
        new_lvl = int(args[2])
    except:
        return bot.send_message(message.chat.id, "❌ Неверные данные")
    
    if target == user_id:
        return bot.send_message(message.chat.id, "⛔ Нельзя изменить свою роль")
    
    if new_lvl < 0 or new_lvl > 5:
        return bot.send_message(message.chat.id, "❌ Такого уровня не существует")
    
    admin_lvl = asyncio.run(get_lvl(user_id))
    target_lvl = asyncio.run(get_lvl(target))
    
    if admin_lvl == 4:
        if new_lvl > 1 or target_lvl > 1:
            return bot.send_message(message.chat.id, "⛔ Админ может выдавать только хелпера")
    
    if target_lvl >= admin_lvl:
        return bot.send_message(message.chat.id, "⛔ Нельзя изменить равного или выше")
    
    asyncio.run(add_user(target, "unknown"))
    asyncio.run(set_lvl(target, new_lvl))
    asyncio.run(log_action(user_id, f"Выдал lvl {new_lvl}", target))
    
    try:
        bot.send_message(
            target,
            f"🎉 <b>Вам выдана новая роль</b>\n\n"
            f"👮 Администратор: <code>{user_id}</code>\n"
            f"⭐ Роль: <b>{ADMIN_LEVELS[new_lvl]}</b>",
            parse_mode="HTML"
        )
    except:
        pass
    
    bot.send_message(message.chat.id, "✅ Роль выдана успешно")

@bot.message_handler(commands=["unmakeadmin"])
def unmakeadmin(message):
    user_id = message.from_user.id
    if not asyncio.run(has_access(user_id, 4)):
        return bot.send_message(message.chat.id, nodostup)
    
    args = message.text.split()
    if len(args) < 2:
        return bot.send_message(message.chat.id, "❌ Использование: /unmakeadmin id")
    
    try:
        target = int(args[1])
    except:
        return bot.send_message(message.chat.id, "❌ Неверный id")
    
    if target == user_id:
        return bot.send_message(message.chat.id, "⛔ Нельзя снимать свою роль")
    
    admin_lvl = asyncio.run(get_lvl(user_id))
    target_lvl = asyncio.run(get_lvl(target))
    
    if admin_lvl == 4 and target_lvl > 1:
        return bot.send_message(message.chat.id, "⛔ Админ может снять только хелпера")
    
    if target_lvl >= admin_lvl:
        return bot.send_message(message.chat.id, "⛔ Нельзя снимать равного или выше")
    
    asyncio.run(set_lvl(target, 0))
    asyncio.run(log_action(user_id, "Снял админку", target))
    
    try:
        bot.send_message(
            target,
            f"❌ <b>Ваша роль была снята</b>\n\n"
            f"👮 Администратор: <code>{user_id}</code>\n"
            f"📉 Теперь вы: <b>{ADMIN_LEVELS[0]}</b>",
            parse_mode="HTML"
        )
    except:
        pass
    
    bot.send_message(message.chat.id, "✅ Роль снята успешно")

# ========== ЗАПУСК БОТА ==========
async def main():
    await init_db()
    print("Бот полностью работает 🚀")
    bot.infinity_polling()

if __name__ == "__main__":
    asyncio.run(main())