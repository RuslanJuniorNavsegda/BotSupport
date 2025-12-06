import os
import logging
import json
import asyncio
from pathlib import Path
from dotenv import load_dotenv
from telegram import Update, MessageEntity, User
from telegram.ext import Application, CommandHandler, MessageHandler, ContextTypes, filters
from telegram.error import TelegramError, RetryAfter, TimedOut, NetworkError

# Загружаем переменные окружения
load_dotenv()

# Настройка логирования
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# Токен бота из переменных окружения
BOT_TOKEN = os.getenv('BOT_TOKEN')

if not BOT_TOKEN:
    raise ValueError("BOT_TOKEN не найден в переменных окружения!")

# Файл для хранения участников групп
MEMBERS_FILE = Path("group_members.json")

# Загружаем сохраненных участников
def load_members():
    """Загружает список участников из файла"""
    if MEMBERS_FILE.exists():
        try:
            with open(MEMBERS_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception as e:
            logger.error(f"Ошибка при загрузке участников: {e}")
            return {}
    return {}

# Сохраняем участников
def save_members(members_dict):
    """Сохраняет список участников в файл"""
    try:
        with open(MEMBERS_FILE, 'w', encoding='utf-8') as f:
            json.dump(members_dict, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.error(f"Ошибка при сохранении участников: {e}")

# Инициализируем словарь участников
group_members = load_members()

# Словарь для отслеживания активного режима импорта по chat_id
import_mode = {}


async def check_group(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Проверяет, что команда используется в группе или супергруппе"""
    chat = update.effective_chat
    
    if chat.type not in ['group', 'supergroup']:
        await update.message.reply_text("Эта команда работает только в группах и супергруппах!")
        return False
    
    return True


async def add_member(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда для добавления участника в список"""
    if not await check_group(update, context):
        return
    
    if not context.args:
        await update.message.reply_text(
            "❌ Укажите username участника для добавления.\n\n"
            "Пример: /add @username\n"
            "Или: /add username (без @)"
        )
        return
    
    chat_id = str(update.effective_chat.id)
    username = context.args[0].lstrip('@')
    
    # Инициализируем список для группы, если его нет
    if chat_id not in group_members:
        group_members[chat_id] = {}
    
    # Проверяем, есть ли уже такой участник
    for user_id, user_data in group_members[chat_id].items():
        if user_data.get('username') == username:
            await update.message.reply_text(
                f"⚠️ Участник @{username} уже есть в списке!"
            )
            return
    
    # Сохраняем участника (используем username как ключ для простоты)
    # Если username уже используется как ключ, используем префикс
    member_key = f"@{username}"
    if member_key in group_members[chat_id]:
        await update.message.reply_text(
            f"⚠️ Участник @{username} уже есть в списке!"
        )
        return
    
    group_members[chat_id][member_key] = {
        'username': username,
        'first_name': None,
        'last_name': None,
        'is_bot': False
    }
    save_members(group_members)
    
    await update.message.reply_text(
        f"✅ Участник @{username} добавлен в список!"
    )
    logger.info(f"Добавлен участник @{username} в группу {chat_id}")


async def add_many_members(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда для массового добавления участников в список"""
    if not await check_group(update, context):
        return
    
    if not context.args:
        await update.message.reply_text(
            "❌ Укажите username участников для добавления.\n\n"
            "Пример: /addmany @user1 @user2 @user3\n"
            "Или: /addmany user1 user2 user3 (без @)"
        )
        return
    
    chat_id = str(update.effective_chat.id)
    
    # Инициализируем список для группы, если его нет
    if chat_id not in group_members:
        group_members[chat_id] = {}
    
    added = []
    skipped = []
    
    # Обрабатываем всех участников из аргументов
    for arg in context.args:
        username = arg.lstrip('@').strip()
        if not username:
            continue
        
        member_key = f"@{username}"
        
        # Проверяем, есть ли уже такой участник
        if member_key in group_members[chat_id]:
            skipped.append(username)
            continue
        
        # Проверяем по username в данных
        exists = False
        for user_id, user_data in group_members[chat_id].items():
            if user_data.get('username') == username:
                skipped.append(username)
                exists = True
                break
        
        if exists:
            continue
        
        # Добавляем участника
        group_members[chat_id][member_key] = {
            'username': username,
            'first_name': None,
            'last_name': None,
            'is_bot': False
        }
        added.append(username)
    
    # Сохраняем изменения
    if added:
        save_members(group_members)
    
    # Формируем ответ
    result_parts = []
    if added:
        result_parts.append(f"✅ Добавлено: {len(added)} участников")
        if len(added) <= 10:
            result_parts.append("\n" + "\n".join(f"  • @{u}" for u in added))
    
    if skipped:
        result_parts.append(f"\n⚠️ Пропущено (уже в списке): {len(skipped)}")
        if len(skipped) <= 10:
            result_parts.append("\n" + "\n".join(f"  • @{u}" for u in skipped))
    
    if not added and not skipped:
        await update.message.reply_text("❌ Не удалось добавить ни одного участника.")
        return
    
    result_message = "\n".join(result_parts)
    if len(result_message) > 4096:
        # Если сообщение слишком длинное, отправляем краткую версию
        result_message = f"✅ Добавлено: {len(added)} участников"
        if skipped:
            result_message += f"\n⚠️ Пропущено: {len(skipped)} участников"
    
    await update.message.reply_text(result_message)
    logger.info(f"Добавлено {len(added)} участников в группу {chat_id} через /addmany")


async def remove_member(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда для удаления участника из списка"""
    if not await check_group(update, context):
        return
    
    if not context.args:
        await update.message.reply_text(
            "❌ Укажите username участника для удаления.\n\n"
            "Пример: /remove @username\n"
            "Или: /remove username (без @)"
        )
        return
    
    chat_id = str(update.effective_chat.id)
    username = context.args[0].lstrip('@')
    
    if chat_id not in group_members or not group_members[chat_id]:
        await update.message.reply_text("❌ Список участников пуст!")
        return
    
    # Ищем и удаляем участника (проверяем и по ключу, и по username в данных для совместимости)
    member_key = f"@{username}"
    removed = False
    
    # Сначала пробуем найти по ключу
    if member_key in group_members[chat_id]:
        del group_members[chat_id][member_key]
        removed = True
    else:
        # Если не нашли по ключу, ищем по username в данных (для совместимости со старыми данными)
        for user_id, user_data in list(group_members[chat_id].items()):
            if user_data.get('username') == username:
                del group_members[chat_id][user_id]
                removed = True
                break
    
    if removed:
        save_members(group_members)
        await update.message.reply_text(
            f"✅ Участник @{username} удален из списка!"
        )
        logger.info(f"Удален участник @{username} из группы {chat_id}")
    else:
        await update.message.reply_text(
            f"❌ Участник @{username} не найден в списке!"
        )


async def list_members(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда для просмотра списка участников"""
    if not await check_group(update, context):
        return
    
    chat_id = str(update.effective_chat.id)
    saved_members = group_members.get(chat_id, {})
    
    if not saved_members:
        await update.message.reply_text(
            "❌ Список участников пуст.\n\n"
            "Используйте /add @username для добавления участников."
        )
        return
    
    # Формируем список участников
    members_list = []
    for user_id, user_data in saved_members.items():
        if not user_data.get('is_bot', False):
            username = user_data.get('username')
            if username:
                members_list.append(f"@{username}")
            else:
                name = user_data.get('first_name') or user_data.get('last_name') or "Без имени"
                members_list.append(f"{name} (без username)")
    
    if not members_list:
        await update.message.reply_text("❌ В списке нет участников для тегания.")
        return
    
    members_text = "\n".join(f"• {member}" for member in members_list)
    message = f"📋 Список участников ({len(members_list)}):\n\n{members_text}"
    
    # Если сообщение слишком длинное, разбиваем на части
    if len(message) > 4096:
        # Отправляем по частям
        parts = [members_list[i:i+30] for i in range(0, len(members_list), 30)]
        for i, part in enumerate(parts):
            part_text = "\n".join(f"• {member}" for member in part)
            header = f"📋 Список участников (часть {i+1} из {len(parts)}, всего {len(members_list)}):\n\n"
            await update.message.reply_text(header + part_text)
    else:
        await update.message.reply_text(message)


async def clear_members(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда для очистки списка участников"""
    if not await check_group(update, context):
        return
    
    chat_id = str(update.effective_chat.id)
    
    if chat_id not in group_members or not group_members[chat_id]:
        await update.message.reply_text("❌ Список участников уже пуст!")
        return
    
    count = len(group_members[chat_id])
    group_members[chat_id] = {}
    save_members(group_members)
    
    await update.message.reply_text(
        f"✅ Список участников очищен! Удалено {count} участников."
    )
    logger.info(f"Очищен список участников в группе {chat_id}")


async def import_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда для импорта участников из пересланного сообщения"""
    if not await check_group(update, context):
        return
    
    chat_id = str(update.effective_chat.id)
    
    # Активируем режим импорта для этого чата
    import_mode[chat_id] = True
    
    await update.message.reply_text(
        "📥 Режим импорта активирован!\n\n"
        "Перешлите мне сообщение с упоминаниями участников (через @username),\n"
        "и я автоматически добавлю всех в список.\n\n"
        "💡 Совет: можно переслать сообщение с тегами из другой группы."
    )


async def import_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик пересланных сообщений и обычных сообщений с упоминаниями для импорта участников"""
    # Проверяем базовые условия
    if not update.message:
        return
    
    chat_id = str(update.effective_chat.id)
    
    # Логируем все вызовы обработчика для отладки
    logger.debug(f"import_handler вызван для чата {chat_id}")
    logger.debug(f"Режим импорта активен: {chat_id in import_mode and import_mode.get(chat_id, False)}")
    
    # Проверяем, активен ли режим импорта для этого чата (ПЕРВОЕ ПРОВЕРЯЕМ!)
    if chat_id not in import_mode or not import_mode[chat_id]:
        return
    
    # Проверяем, что команда используется в группе
    if not await check_group(update, context):
        import_mode[chat_id] = False
        return
    
    message = update.message
    
    # Проверяем, что сообщение НЕ является командой (чтобы не конфликтовать с другими командами)
    if message.text and message.text.startswith('/'):
        return
    
    # Принимаем как пересланные сообщения, так и обычные сообщения с упоминаниями
    # Проверяем наличие текста или подписи
    has_text = bool(message.text or message.caption)
    has_entities = bool(message.entities or message.caption_entities)
    
    logger.debug(f"has_text: {has_text}, has_entities: {has_entities}")
    
    if not has_text:
        # Если нет текста или подписи, деактивируем режим и сообщаем об ошибке
        import_mode[chat_id] = False
        logger.warning(f"Сообщение не содержит текста или подписи")
        await message.reply_text(
            "❌ Сообщение не содержит текста.\n\n"
            "Перешлите сообщение с текстом или напишите сообщение с упоминаниями @username."
        )
        return
    
    if not has_entities:
        # Если нет entities, деактивируем режим и сообщаем об ошибке
        import_mode[chat_id] = False
        logger.warning(f"Сообщение не содержит entities (упоминаний)")
        await message.reply_text(
            "❌ В сообщении не найдено упоминаний участников.\n\n"
            "💡 Важно: упоминания должны быть кликабельными (@username), а не просто текстом.\n\n"
            "Попробуйте:\n"
            "• Написать сообщение и использовать автодополнение при вводе @username\n"
            "• Переслать сообщение, где упоминания уже есть как ссылки\n"
            "• Убедитесь, что выбран правильный пользователь из списка автодополнения"
        )
        return
    
    # message уже определен выше
    
    # Инициализируем список для группы, если его нет
    if chat_id not in group_members:
        group_members[chat_id] = {}
    
    added = []
    skipped = []
    
    # Логируем начало обработки
    logger.info(f"Начало импорта участников в группу {chat_id}")
    logger.debug(f"Текст сообщения: {message.text[:100] if message.text else 'Нет текста'}")
    logger.debug(f"Entities в тексте: {len(message.entities) if message.entities else 0}")
    logger.debug(f"Caption entities: {len(message.caption_entities) if message.caption_entities else 0}")
    
    # Вспомогательная функция для обработки одного упоминания
    def process_user(user_obj=None, username=None):
        """
        Обрабатывает пользователя при импорте
        Args:
            user_obj: Telegram User объект (если доступен, содержит user_id)
            username: Username пользователя (если user_obj не доступен)
        """
        if user_obj:
            # Если есть user объект, используем его данные
            if user_obj.is_bot:
                return False
            
            username = user_obj.username
            user_id = user_obj.id
            
            if not username:
                # Если нет username, используем user_id как идентификатор
                user_id_key = f"user_{user_id}"
                if user_id_key in group_members[chat_id]:
                    return False
                
                group_members[chat_id][user_id_key] = {
                    'user_id': user_id,
                    'username': None,
                    'first_name': user_obj.first_name,
                    'last_name': user_obj.last_name,
                    'is_bot': False
                }
                added.append(f"{user_obj.first_name or 'Пользователь'}")
                return True
            
            # Используем username как ключ, но сохраняем user_id
            member_key = f"@{username}"
        else:
            # Только username, без user_id
            if not username:
                return False
            member_key = f"@{username}"
            user_id = None
        
        # Проверяем, есть ли уже такой участник
        if member_key in group_members[chat_id]:
            if username and username not in skipped:
                skipped.append(username)
            return False
        
        # Проверяем по username в данных (для совместимости)
        for key, user_data in group_members[chat_id].items():
            if user_data.get('username') == username:
                if username and username not in skipped:
                    skipped.append(username)
                return False
        
        # Добавляем участника
        user_data = {
            'username': username,
            'first_name': user_obj.first_name if user_obj else None,
            'last_name': user_obj.last_name if user_obj else None,
            'is_bot': False
        }
        
        # Сохраняем user_id, если доступен
        if user_id:
            user_data['user_id'] = user_id
        
        group_members[chat_id][member_key] = user_data
        if username:
            added.append(username)
        else:
            added.append(f"{user_data['first_name'] or 'Пользователь'}")
        return True
    
    # Извлекаем упоминания из entities в тексте сообщения
    if message.text and message.entities:
        logger.debug(f"Обработка {len(message.entities)} entities в тексте сообщения")
        for entity in message.entities:
            logger.debug(f"Entity type: {entity.type}, offset: {entity.offset}, length: {entity.length}")
            if entity.type == MessageEntity.MENTION:
                # Извлекаем username из текста сообщения
                username = message.text[entity.offset+1:entity.offset+entity.length].strip('@')
                logger.debug(f"Найдено упоминание: @{username}")
                process_user(username=username)
            elif entity.type == MessageEntity.TEXT_MENTION:
                # Обработка текстовых упоминаний (через user ID) - ПРИОРИТЕТ!
                user = entity.user
                if user and not user.is_bot:
                    logger.debug(f"Найдено TEXT_MENTION: user_id={user.id}, username=@{user.username}")
                    process_user(user_obj=user)
    
    # Извлекаем упоминания из entities в подписи (caption)
    if message.caption and message.caption_entities:
        logger.debug(f"Обработка {len(message.caption_entities)} entities в подписи")
        for entity in message.caption_entities:
            logger.debug(f"Caption entity type: {entity.type}, offset: {entity.offset}, length: {entity.length}")
            if entity.type == MessageEntity.MENTION:
                # Извлекаем username из подписи
                username = message.caption[entity.offset+1:entity.offset+entity.length].strip('@')
                logger.debug(f"Найдено упоминание в подписи: @{username}")
                process_user(username=username)
            elif entity.type == MessageEntity.TEXT_MENTION:
                # Обработка текстовых упоминаний в подписи - ПРИОРИТЕТ!
                user = entity.user
                if user and not user.is_bot:
                    logger.debug(f"Найдено TEXT_MENTION в подписи: user_id={user.id}, username=@{user.username}")
                    process_user(user_obj=user)
    
    # Сохраняем изменения
    if added:
        save_members(group_members)
    
    # Деактивируем режим импорта
    import_mode[chat_id] = False
    
    # Формируем ответ
    logger.info(f"Импорт завершен. Добавлено: {len(added)}, Пропущено: {len(skipped)}")
    
    if not added and not skipped:
        logger.warning(f"Не найдено ни одного упоминания в сообщении")
        await message.reply_text(
            "❌ Не удалось найти упоминания участников в сообщении.\n\n"
            "Убедитесь, что в сообщении есть упоминания через @username.\n\n"
            "💡 Подсказки:\n"
            "• Используйте кликабельные упоминания (@username), а не обычный текст\n"
            "• Перешлите сообщение с тегами или напишите новое сообщение с упоминаниями\n"
            "• Проверьте, что упоминания выделены как ссылки в Telegram"
        )
        return
    
    result_parts = []
    if added:
        result_parts.append(f"✅ Импорт завершен! Добавлено: {len(added)} участников")
        if len(added) <= 15:
            result_parts.append("\n" + "\n".join(f"  • @{u}" for u in added))
    
    if skipped:
        result_parts.append(f"\n⚠️ Пропущено (уже в списке): {len(skipped)}")
        if len(skipped) <= 10:
            result_parts.append("\n" + "\n".join(f"  • @{u}" for u in skipped))
    
    result_message = "\n".join(result_parts)
    if len(result_message) > 4096:
        result_message = f"✅ Импорт завершен! Добавлено: {len(added)} участников"
        if skipped:
            result_message += f"\n⚠️ Пропущено: {len(skipped)} участников"
    
    await message.reply_text(result_message)
    logger.info(f"Импортировано {len(added)} участников в группу {chat_id} через /import")


async def send_message_with_retry(update: Update, text: str, parse_mode=None, entities=None, max_retries=3, delay=1):
    """
    Отправляет сообщение с повторными попытками при ошибках
    
    Args:
        update: Update объект для отправки ответа
        text: Текст сообщения
        parse_mode: Режим парсинга (Markdown, HTML и т.д.) - НЕ используется при entities
        entities: Список MessageEntity для упоминаний
        max_retries: Максимальное количество попыток
        delay: Начальная задержка между попытками (секунды)
    
    Returns:
        True если сообщение отправлено успешно, False в противном случае
    """
    for attempt in range(max_retries):
        try:
            # Если есть entities, используем их (они приоритетнее parse_mode)
            if entities:
                await update.message.reply_text(text, entities=entities)
            else:
                await update.message.reply_text(text, parse_mode=parse_mode)
            return True
        except RetryAfter as e:
            # Telegram просит подождать определенное время
            wait_time = e.retry_after + 1
            logger.warning(f"Rate limit достигнут. Ожидание {wait_time} секунд...")
            await asyncio.sleep(wait_time)
        except (TimedOut, NetworkError) as e:
            # Сетевые ошибки - пробуем еще раз с задержкой
            if attempt < max_retries - 1:
                wait_time = delay * (attempt + 1)  # Экспоненциальная задержка
                logger.warning(f"Сетевая ошибка (попытка {attempt + 1}/{max_retries}). Повтор через {wait_time} сек...")
                await asyncio.sleep(wait_time)
            else:
                logger.error(f"Не удалось отправить сообщение после {max_retries} попыток: {e}")
                return False
        except TelegramError as e:
            # Другие ошибки Telegram
            logger.error(f"Ошибка Telegram при отправке сообщения (попытка {attempt + 1}/{max_retries}): {e}")
            if attempt < max_retries - 1:
                await asyncio.sleep(delay * (attempt + 1))
            else:
                return False
        except Exception as e:
            # Неожиданные ошибки
            logger.error(f"Неожиданная ошибка при отправке сообщения: {e}", exc_info=True)
            return False
    
    return False


async def tag_all(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда для тегания всех участников из списка с надежной отправкой"""
    if not await check_group(update, context):
        return
    
    # Получаем текст сообщения (если есть)
    message_text = ""
    if context.args:
        message_text = " ".join(context.args)
    
    try:
        chat_id = str(update.effective_chat.id)
        chat = update.effective_chat
        
        # Получаем сохраненных участников для этой группы
        saved_members = group_members.get(chat_id, {})
        
        if not saved_members:
            await update.message.reply_text(
                "❌ Список участников пуст.\n\n"
                "Используйте /add @username для добавления участников в список."
            )
            return
        
        # Получаем актуальные user_id через get_chat_member для максимальной надежности
        members_data = []
        not_found = []
        bot = context.bot
        
        # Отправляем уведомление о начале процесса
        status_msg = await update.message.reply_text(
            "🔄 Получаю актуальные данные участников...\n"
            f"Обрабатываю {len(saved_members)} записей..."
        )
        
        processed = 0
        for member_key, user_data in saved_members.items():
            if user_data.get('is_bot', False):
                continue
            
            processed += 1
            user_id = user_data.get('user_id')
            username = user_data.get('username')
            first_name = user_data.get('first_name')
            last_name = user_data.get('last_name')
            
            # ПРИОРИТЕТ 1: Если уже есть user_id, проверяем актуальность через get_chat_member
            if user_id:
                try:
                    # Проверяем, что пользователь все еще в группе
                    chat_member = await bot.get_chat_member(chat.id, user_id)
                    if chat_member.status in ['member', 'administrator', 'creator', 'restricted']:
                        # Обновляем данные из актуального состояния
                        actual_user = chat_member.user
                        members_data.append({
                            'user_id': actual_user.id,
                            'username': actual_user.username or username,
                            'display_name': actual_user.first_name or first_name or username or "Пользователь",
                            'first_name': actual_user.first_name,
                            'last_name': actual_user.last_name
                        })
                    else:
                        # Пользователь покинул группу или заблокирован
                        not_found.append(username or f"ID:{user_id}")
                        logger.info(f"Пользователь {user_id} ({username}) не является активным участником группы")
                    # Небольшая задержка для избежания rate limiting
                    if processed % 10 == 0:
                        await asyncio.sleep(0.1)
                except TelegramError as e:
                    # Пользователь не найден в группе или заблокировал бота
                    logger.warning(f"Не удалось получить данные для user_id {user_id} ({username}): {e}")
                    not_found.append(username or f"ID:{user_id}")
                    # Небольшая задержка даже при ошибке
                    await asyncio.sleep(0.1)
                except Exception as e:
                    logger.error(f"Неожиданная ошибка при получении данных для user_id {user_id}: {e}")
                    not_found.append(username or f"ID:{user_id}")
            # ПРИОРИТЕТ 2: Если нет user_id, но есть username, используем его как fallback
            elif username:
                # Используем username упоминание как fallback
                # Это менее надежно, но лучше чем ничего
                members_data.append({
                    'user_id': None,
                    'username': username,
                    'display_name': first_name or username or "Пользователь",
                    'first_name': first_name,
                    'last_name': last_name
                })
            else:
                # Нет ни user_id, ни username - пропускаем
                not_found.append(f"Без username (ключ: {member_key})")
        
        # Удаляем статусное сообщение
        try:
            await status_msg.delete()
        except:
            pass
        
        if not members_data:
            await update.message.reply_text(
                "❌ Не удалось найти участников для тегания.\n\n"
                f"⚠️ Проблемы с {len(not_found)} участниками.\n\n"
                "💡 Совет: используйте /import для добавления участников - это сохраняет user_id для гарантированных уведомлений."
            )
            return
        
        # Используем меньший размер батча для максимальной надежности
        # TEXT_MENTION более надежен, но требует больше места в сообщении
        MAX_MENTIONS = 15  # Уменьшено для гарантированной доставки
        total_members = len(members_data)
        
        # Отправляем уведомление о начале отправки
        guaranteed_count = sum(1 for m in members_data if m.get('user_id') is not None)
        if total_members > MAX_MENTIONS:
            status_msg_send = await update.message.reply_text(
                f"🔄 Отправка уведомлений {total_members} участникам...\n"
                f"🔔 Гарантированные уведомления: {guaranteed_count}\n"
                f"Это может занять некоторое время."
            )
        else:
            status_msg_send = None
        
        # Вспомогательная функция для формирования сообщения с MessageEntity
        def build_message_with_entities(batch, include_text=False):
            """
            Формирует текст сообщения и список MessageEntity для упоминаний
            Приоритет: TEXT_MENTION с user_id > MENTION с @username
            Args:
                batch: Список словарей с данными участников
                include_text: Включать ли дополнительный текст сообщения
            Returns:
                tuple: (text, entities)
            """
            # Используем импорты из начала файла
            ME = MessageEntity
            
            text_parts = []
            entities = []
            current_offset = 0
            
            for idx, member in enumerate(batch):
                user_id = member.get('user_id')
                username = member.get('username')
                display_name = member['display_name']
                first_name = member.get('first_name')
                last_name = member.get('last_name')
                
                # ПРИОРИТЕТ 1: TEXT_MENTION с user_id (самый надежный способ)
                if user_id:
                    # Создаем User объект для TEXT_MENTION
                    user_obj = User(
                        id=user_id,
                        first_name=first_name or display_name,
                        last_name=last_name,
                        username=username,
                        is_bot=False
                    )
                    # Используем имя пользователя для отображения
                    mention_text = display_name
                    text_parts.append(mention_text)
                    
                    # Создаем TEXT_MENTION entity (ГАРАНТИРОВАННОЕ уведомление)
                    entities.append(ME(ME.TEXT_MENTION, current_offset, len(mention_text), user=user_obj))
                    current_offset += len(mention_text)
                # ПРИОРИТЕТ 2: MENTION с @username (fallback)
                elif username:
                    # Используем @username для упоминания
                    mention_text = f"@{username}"
                    text_parts.append(mention_text)
                    
                    # Создаем MENTION entity
                    entities.append(ME(ME.MENTION, current_offset, len(mention_text)))
                    current_offset += len(mention_text)
                else:
                    # Нет ни user_id, ни username - просто имя без упоминания
                    text_parts.append(display_name)
                    current_offset += len(display_name)
                
                # Добавляем пробел (кроме последнего)
                if idx < len(batch) - 1:
                    text_parts.append(" ")
                    current_offset += 1
            
            # Формируем итоговый текст
            full_text = "".join(text_parts)
            
            # Добавляем дополнительный текст, если нужно
            if include_text and message_text:
                full_text += f"\n\n{message_text}"
            
            return full_text, entities
        
        # Обновляем данные участников в файле с актуальными user_id
        updated_count = 0
        for member_data in members_data:
            if member_data.get('user_id'):
                username = member_data.get('username')
                if username:
                    member_key = f"@{username}"
                    if chat_id in group_members and member_key in group_members[chat_id]:
                        # Обновляем user_id если его не было
                        if not group_members[chat_id][member_key].get('user_id'):
                            group_members[chat_id][member_key]['user_id'] = member_data['user_id']
                            group_members[chat_id][member_key]['first_name'] = member_data.get('first_name')
                            group_members[chat_id][member_key]['last_name'] = member_data.get('last_name')
                            updated_count += 1
        
        # Сохраняем обновленные данные
        if updated_count > 0:
            save_members(group_members)
            logger.info(f"Обновлено {updated_count} записей с user_id")
        
        # Отправляем сообщения батчами с обработкой ошибок
        sent_count = 0
        failed_count = 0
        failed_members = []
        failed_batches = []
        
        # Разбиваем на батчи
        batches = [members_data[i:i + MAX_MENTIONS] for i in range(0, total_members, MAX_MENTIONS)]
        total_batches = len(batches)
        
        for batch_num, batch in enumerate(batches, 1):
            # Формируем сообщение с entities
            include_text = (batch_num == 1 and message_text)
            full_message, entities = build_message_with_entities(batch, include_text=include_text)
            
            # Проверяем длину сообщения (Telegram ограничивает до 4096 символов)
            if len(full_message) > 4000:
                # Если сообщение слишком длинное, разбиваем батч на более мелкие части
                logger.warning(f"Батч {batch_num} слишком длинный ({len(full_message)} символов). Разбиваем на части...")
                sub_batch_size = MAX_MENTIONS // 2
                sub_batches = [batch[i:i + sub_batch_size] for i in range(0, len(batch), sub_batch_size)]
                
                for sub_num, sub_batch in enumerate(sub_batches, 1):
                    sub_include_text = (batch_num == 1 and sub_num == 1 and message_text)
                    sub_message, sub_entities = build_message_with_entities(sub_batch, include_text=sub_include_text)
                    
                    success = await send_message_with_retry(
                        update,
                        sub_message,
                        entities=sub_entities,
                        max_retries=3,
                        delay=1
                    )
                    
                    if success:
                        sent_count += len(sub_batch)
                        logger.info(
                            f"Подбатч {sub_num} батча {batch_num} отправлен успешно. "
                            f"Упомянуто {len(sub_batch)} участников."
                        )
                    else:
                        failed_count += len(sub_batch)
                        failed_members.extend(sub_batch)
                        logger.error(
                            f"ОШИБКА: Подбатч {sub_num} батча {batch_num} не удалось отправить. "
                            f"Пропущено {len(sub_batch)} участников."
                        )
                    
                    # Задержка между подбатчами
                    if sub_num < len(sub_batches):
                        await asyncio.sleep(1)
            else:
                # Отправляем обычный батч с повторами и entities
                success = await send_message_with_retry(
                    update, 
                    full_message, 
                    entities=entities,
                    max_retries=3,
                    delay=1
                )
                
                if success:
                    sent_count += len(batch)
                    logger.info(
                        f"Батч {batch_num}/{total_batches} отправлен успешно. "
                        f"Упомянуто {len(batch)} участников."
                    )
                else:
                    # Если батч не отправился, пробуем отправить по частям
                    logger.warning(
                        f"Батч {batch_num} не отправился целиком. "
                        f"Пробуем отправить по частям..."
                    )
                    
                    # Разбиваем на части по 10 участников (меньше для большей надежности)
                    chunk_size = 10
                    chunks = [batch[i:i + chunk_size] for i in range(0, len(batch), chunk_size)]
                    
                    for chunk_num, chunk in enumerate(chunks, 1):
                        chunk_message, chunk_entities = build_message_with_entities(chunk, include_text=False)
                        
                        chunk_success = await send_message_with_retry(
                            update,
                            chunk_message,
                            entities=chunk_entities,
                            max_retries=2,
                            delay=1.5
                        )
                        
                        if chunk_success:
                            sent_count += len(chunk)
                            logger.info(
                                f"Часть {chunk_num} батча {batch_num} отправлена. "
                                f"Упомянуто {len(chunk)} участников."
                            )
                        else:
                            failed_count += len(chunk)
                            failed_members.extend(chunk)
                            logger.error(
                                f"ОШИБКА: Часть {chunk_num} батча {batch_num} не отправлена. "
                                f"Пропущено {len(chunk)} участников."
                            )
                        
                        # Задержка между частями
                        if chunk_num < len(chunks):
                            await asyncio.sleep(1.5)
                    
                    failed_batches.append(batch_num)
            
            # Добавляем задержку между батчами для избежания rate limiting
            # Большая задержка после первого батча, меньшая между остальными
            if batch_num < total_batches:
                if batch_num == 1:
                    await asyncio.sleep(2)  # Большая задержка после первого сообщения
                else:
                    await asyncio.sleep(1.5)  # Обычная задержка между сообщениями
        
        # Подсчитываем статистику по типам упоминаний
        guaranteed_notifications = sum(1 for m in members_data if m.get('user_id') is not None)
        username_only = total_members - guaranteed_notifications
        
        # Формируем итоговое сообщение
        if failed_count == 0:
            # Все успешно отправлено
            result_parts = [f"✅ Успешно отмечено {sent_count} из {total_members} участников!"]
            if guaranteed_notifications > 0:
                result_parts.append(f"🔔 Гарантированные уведомления (через user_id): {guaranteed_notifications}")
            if username_only > 0:
                result_parts.append(f"📝 Упоминания через @username: {username_only}")
            if not_found:
                result_parts.append(f"\n⚠️ Не найдено в группе: {len(not_found)} участников")
            result_message = "\n".join(result_parts)
        else:
            # Были ошибки
            result_parts = [
                f"⚠️ Отправка завершена с ошибками:",
                f"✅ Отправлено: {sent_count} участников",
                f"❌ Пропущено: {failed_count} участников"
            ]
            if guaranteed_notifications > 0:
                result_parts.append(f"🔔 Гарантированные уведомления: {guaranteed_notifications}")
            if failed_batches:
                result_parts.append(f"📋 Проблемные батчи: {', '.join(map(str, failed_batches))}")
            if not_found:
                result_parts.append(f"\n⚠️ Не найдено в группе: {len(not_found)} участников")
            result_message = "\n".join(result_parts)
            
            logger.warning(
                f"Не все участники были упомянуты в чате {chat_id}. "
                f"Успешно: {sent_count}, Пропущено: {failed_count}, "
                f"Гарантированные: {guaranteed_notifications}"
            )
        
        # Удаляем статусное сообщение о начале отправки (если было)
        if status_msg_send:
            try:
                await status_msg_send.delete()
            except:
                pass
        
        # Отправляем итоговое сообщение
        await update.message.reply_text(result_message)
        
        logger.info(
            f"Команда /tagall выполнена пользователем "
            f"{update.effective_user.username or update.effective_user.id} в чате {chat_id}. "
            f"Успешно: {sent_count}/{total_members}"
        )
        
    except Exception as e:
        logger.error(f"Критическая ошибка при выполнении команды tag_all: {e}", exc_info=True)
        await update.message.reply_text(
            "❌ Произошла критическая ошибка при тегании участников. "
            "Попробуйте позже или обратитесь к администратору."
        )




async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда /start"""
    chat = update.effective_chat
    
    # Если команда вызвана в группе, показываем статистику
    if chat.type in ['group', 'supergroup']:
        chat_id = str(chat.id)
        saved_count = len(group_members.get(chat_id, {}))
        
        message = (
            "Привет! Я бот для тегания участников группы.\n\n"
            f"📊 В списке: {saved_count} участников\n\n"
            "📋 Команды для управления списком:\n"
            "/add @username - добавить участника в список\n"
            "/addmany @user1 @user2 @user3 - добавить несколько участников\n"
            "/import - импорт участников из пересланного сообщения\n"
            "/remove @username - удалить участника из списка\n"
            "/list - показать список участников\n"
            "/clear - очистить весь список\n\n"
            "🔔 Команды для тегания:\n"
            "/tagall [текст] - отметить всех из списка\n\n"
            "/help - подробная справка"
        )
    else:
        message = (
            "Привет! Я бот для тегания участников группы.\n\n"
            "Добавьте меня в группу и используйте команды для управления списком участников.\n\n"
            "/help - показать справку"
        )
    
    await update.message.reply_text(message)


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда /help"""
    await update.message.reply_text(
        "📋 Справка по командам:\n\n"
        "🔧 Управление списком участников:\n"
        "/add @username - добавить участника в список\n"
        "   Пример: /add @username\n\n"
        "/addmany @user1 @user2 @user3 - добавить несколько участников сразу\n"
        "   Пример: /addmany @user1 @user2 @user3\n\n"
        "/import - импорт участников из пересланного сообщения\n"
        "   1. Отправьте команду /import\n"
        "   2. Перешлите сообщение с упоминаниями (@username)\n"
        "   3. Бот автоматически добавит всех участников в список\n\n"
        "/remove @username - удалить участника из списка\n"
        "   Пример: /remove @username\n\n"
        "/list - показать всех участников в списке\n\n"
        "/clear - очистить весь список участников\n\n"
        "🔔 Тегание участников:\n"
        "/tagall [текст] - отметить всех участников из списка\n"
        "   Пример: /tagall Важное объявление!\n\n"
        "💡 Как это работает:\n"
        "1. Добавьте участников в список командой /add @username\n"
        "2. Используйте /tagall для отметки всех из списка\n"
        "3. Каждый участник получит уведомление через @username\n\n"
        "✅ Уведомления приходят даже при выключенных уведомлениях чата!"
    )


def main():
    """Запуск бота"""
    # Создаем приложение
    application = Application.builder().token(BOT_TOKEN).build()
    
    # Регистрируем обработчики команд
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("tagall", tag_all))
    application.add_handler(CommandHandler("add", add_member))
    application.add_handler(CommandHandler("addmany", add_many_members))
    application.add_handler(CommandHandler("import", import_command))
    application.add_handler(CommandHandler("remove", remove_member))
    application.add_handler(CommandHandler("list", list_members))
    application.add_handler(CommandHandler("clear", clear_members))
    
    # Обработчик пересланных сообщений для импорта
    application.add_handler(MessageHandler(
        filters.ChatType.GROUPS,
        import_handler
    ))
    
    # Запускаем бота
    logger.info("Бот для тегания участников запущен!")
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == '__main__':
    main()
