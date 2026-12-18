import json
import random
import logging
import asyncio
import os
from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.utils.keyboard import InlineKeyboardBuilder

# --- ЗАГРУЗКА ОКРУЖЕНИЯ ---
load_dotenv()  # Эта функция ищет файл .env и загружает переменные из него
TOKEN = os.environ["TOKEN"]  # Достаем токен из окружения

# На всякий случай проверяем, загрузился ли токен
if not TOKEN:
    exit("Ошибка: BOT_TOKEN не найден в файле .env")

logging.basicConfig(level=logging.INFO)

class QuizStates(StatesGroup):
    choosing_lang = State()
    choosing_ruleset = State()
    choosing_kind = State()
    choosing_mode = State()
    choosing_topic = State()
    in_progress = State()   # вопрос показан, ждём ответ
    answered = State()      # ответ дан, ждём "Далее"

# --- КОНФИГУРАЦИЯ ---
QUESTIONS_PER_TEST = 20

# Наборы правил. Набор показывается в меню только если для выбранного языка в нём есть вопросы.
# Чтобы добавить новый набор: допишите его сюда и укажите "ruleset": "<ключ>" в вопросах.
# Ключ должен совпадать с полем "ruleset" в JSON и быть коротким (он попадает в callback_data, лимит 64 байта).
DEFAULT_RULESET = "ITTF Advanced Rules"  # для вопросов без поля "ruleset"
RULESETS = {
    "Kazakhstan":          {"ru": "Правила Республики Казахстан", "en": "Republic of Kazakhstan rules"},
    "ITTF Handbook":       {"ru": "ITTF Handbook",                "en": "ITTF Handbook"},
    "ITTF Advanced Rules": {"ru": "ITTF Advanced Rules",          "en": "ITTF Advanced Rules"},
}

# Части теста (поле "kind" в вопросах). Меню части показывается, только если в выбранном
# наборе правил есть вопросы больше чем одного вида; иначе шаг пропускается.
KINDS = {
    "rules":     {"ru": "📖 Основные правила",      "en": "📖 Core rules"},
    "situation": {"ru": "🎯 Игровые ситуации",      "en": "🎯 Game situations"},
}

# Темы (поле "topic" в вопросах). Ключи — короткий ASCII (лимит callback_data 64 байта).
TOPICS = {
    "equipment":     {"ru": "Инвентарь и форма",          "en": "Equipment & clothing"},
    "service":       {"ru": "Подача",                     "en": "Service"},
    "rally":         {"ru": "Розыгрыш, переигровки, очки", "en": "Rally, lets & points"},
    "order":         {"ru": "Очерёдность подачи и счёт",  "en": "Order of play & scoring"},
    "expedite":      {"ru": "Ускоренная система",         "en": "Expedite system"},
    "interruptions": {"ru": "Тайм-ауты и перерывы",       "en": "Time-outs & interruptions"},
    "conduct":       {"ru": "Дисциплина и советы",        "en": "Conduct & advice"},
    "procedures":    {"ru": "Процедуры судьи, апелляции", "en": "Umpire procedures & appeals"},
    "disability":    {"ru": "Игроки с инвалидностью",     "en": "Players with disabilities"},
}

# Тексты интерфейса
TXT = {
    "choose_lang":    {"ru": "Выберите язык теста / Choose language:", "en": "Выберите язык теста / Choose language:"},
    "choose_ruleset": {"ru": "Выберите набор правил:", "en": "Choose a rule set:"},
    "choose_kind":    {"ru": "Выберите часть теста:", "en": "Choose a part of the test:"},
    "choose_mode":    {"ru": "Выберите тип теста:", "en": "Choose test type:"},
    "choose_topic":   {"ru": "Выберите тему:", "en": "Choose a topic:"},
    "general":        {"ru": "🎲 Общий тест", "en": "🎲 General test"},
    "by_topic":       {"ru": "📚 По темам", "en": "📚 By topic"},
    "back":           {"ru": "⬅️ Назад", "en": "⬅️ Back"},
    "again":          {"ru": "🔁 Ещё раз", "en": "🔁 Again"},
    "menu":           {"ru": "🏠 В меню", "en": "🏠 Main menu"},
    "no_questions":   {"ru": "Ошибка: вопросы не найдены.", "en": "Error: no questions found."},
}

def t(key, lang):
    return TXT[key][lang]


# --- ПРИВЕТСТВИЕ ---
WELCOME_RU = """Добро пожаловать в {bot_name}

Этот бот поможет подготовиться к экзамену по правилам настольного тенниса.

📚 Доступные Правила:
• ITTF Handbook 
• ITTF Advanced Rules
• Официальные правила Республики Казахстан

📝 Как проходит тест:
• до 20 случайных вопросов из выбранной темы;
• после каждого ответа вы увидите правильный вариант и пояснение;
• в конце — итоговый результат.

Важно знать
Задания составлены по официальным Правилам (https://ttfrk.kz/ru/federation/rules, https://www.ittf.com/),
вопросы сгенерированы искусственным интеллектом.

В вопросах и ответах возможны неточности. Используйте тест для тренировки,
а в спорных случаях сверяйтесь с соответствующими Правилами.

Чтобы начать заново в любой момент, отправьте /start.

Нажмите «Начать», когда будете готовы"""

WELCOME_EN = """Welcome to {bot_name}

This bot helps you prepare for the table tennis rules exam.

📚 Available Rules:
• ITTF Handbook 
• ITTF Advanced Rules
• Official rules of the Republic of Kazakhstan

📝 How the test works:
• up to 20 random questions from the selected topic;
• after each answer you will see the correct option and an explanation;
• at the end — your final score.

Good to know
The questions are based on the official Rules (https://ttfrk.kz/ru/federation/rules, https://www.ittf.com/),
and were generated by artificial intelligence.

Questions and answers may contain inaccuracies. Use the test for practice,
and in disputed cases check the relevant Rules.

To start over at any time, send /start.

Press "Start" when you are ready"""

# --- ЗАГРУЗКА ДАННЫХ ---
def load_questions():
    data = {"ru": [], "en": []}
    for lang in ["ru", "en"]:
        filename = f'questions_{lang}.json'
        if os.path.exists(filename):
            with open(filename, 'r', encoding='utf-8') as f:
                data[lang] = json.load(f)
        else:
            logging.error(f"Файл {filename} не найден!")
    return data

QUESTIONS = load_questions()

def available_rulesets(lang):
    """Ключи наборов правил, в которых есть вопросы на этом языке."""
    present = {q.get("ruleset", DEFAULT_RULESET) for q in QUESTIONS[lang]}
    return [k for k in RULESETS if k in present]

def _select(lang, ruleset, kind=None, topic=None):
    return [q for q in QUESTIONS[lang]
            if q.get("ruleset", DEFAULT_RULESET) == ruleset
            and (kind is None or q.get("kind") == kind)
            and (topic is None or q.get("topic") == topic)]

def kind_counts(lang, ruleset):
    """{kind: количество вопросов} для набора правил (только известные виды)."""
    counts = {}
    for q in _select(lang, ruleset):
        if q.get("kind") in KINDS:
            counts[q["kind"]] = counts.get(q["kind"], 0) + 1
    return {k: counts[k] for k in KINDS if k in counts}

def available_kinds(lang, ruleset):
    return list(kind_counts(lang, ruleset))

def topic_counts(lang, ruleset, kind=None):
    """{topic: количество вопросов} для набора правил (и части теста, если задана)."""
    counts = {}
    for q in _select(lang, ruleset, kind):
        if q.get("topic") in TOPICS:
            counts[q["topic"]] = counts.get(q["topic"], 0) + 1
    return {k: counts[k] for k in TOPICS if k in counts}

def build_pool(lang, ruleset, topic=None, kind=None, n=QUESTIONS_PER_TEST):
    pool = _select(lang, ruleset, kind, topic)
    if topic is not None:
        return random.sample(pool, min(len(pool), n))

    # Общий тест: равномерно по темам, чтобы большие темы не доминировали.
    # Round-robin: в каждом круге берём по одному вопросу из каждой темы
    # (порядок тем случайный), пока не наберём n или вопросы не кончатся.
    by_topic = {}
    for q in pool:
        by_topic.setdefault(q.get("topic"), []).append(q)
    for qs in by_topic.values():
        random.shuffle(qs)

    picked = []
    while len(picked) < n and any(by_topic.values()):
        topics = [k for k, qs in by_topic.items() if qs]
        random.shuffle(topics)
        for k in topics:
            if len(picked) >= n:
                break
            picked.append(by_topic[k].pop())
    random.shuffle(picked)  # темы не идут блоками
    return picked

bot = Bot(token=TOKEN)
dp = Dispatcher()

# --- МЕНЮ ---
async def show_lang_menu(message: types.Message, state: FSMContext, edit: bool = True):
    await state.clear()
    builder = InlineKeyboardBuilder()
    builder.row(
        types.InlineKeyboardButton(text="Русский 🇷🇺", callback_data="lang_ru"),
        types.InlineKeyboardButton(text="English 🇬🇧", callback_data="lang_en")
    )
    text = t("choose_lang", "ru")
    if edit:
        await message.edit_text(text, reply_markup=builder.as_markup())
    else:
        await message.answer(text, reply_markup=builder.as_markup())
    await state.set_state(QuizStates.choosing_lang)

async def show_ruleset_menu(message: types.Message, state: FSMContext):
    lang = (await state.get_data())["lang"]
    builder = InlineKeyboardBuilder()
    for key in available_rulesets(lang):
        builder.row(types.InlineKeyboardButton(text=RULESETS[key][lang], callback_data=f"rs_{key}"))
    builder.row(types.InlineKeyboardButton(text=t("back", lang), callback_data="back_lang"))
    await message.edit_text(t("choose_ruleset", lang), reply_markup=builder.as_markup())
    await state.set_state(QuizStates.choosing_ruleset)

async def show_kind_menu(message: types.Message, state: FSMContext):
    data = await state.get_data()
    lang = data["lang"]
    builder = InlineKeyboardBuilder()
    for key, cnt in kind_counts(lang, data["ruleset"]).items():
        builder.row(types.InlineKeyboardButton(
            text=f"{KINDS[key][lang]} ({cnt})", callback_data=f"kind_{key}"))
    builder.row(types.InlineKeyboardButton(text=t("back", lang), callback_data="back_ruleset"))
    title = f"{RULESETS[data['ruleset']][lang]}\n\n{t('choose_kind', lang)}"
    await message.edit_text(title, reply_markup=builder.as_markup())
    await state.set_state(QuizStates.choosing_kind)

async def show_mode_menu(message: types.Message, state: FSMContext):
    data = await state.get_data()
    lang = data["lang"]
    builder = InlineKeyboardBuilder()
    builder.row(types.InlineKeyboardButton(text=t("general", lang), callback_data="mode_general"))
    builder.row(types.InlineKeyboardButton(text=t("by_topic", lang), callback_data="mode_topic"))
    builder.row(types.InlineKeyboardButton(text=t("back", lang), callback_data="back_kind"))
    scope = RULESETS[data['ruleset']][lang]
    if data.get("kind"):
        scope += f" · {KINDS[data['kind']][lang]}"
    title = f"{scope}\n\n{t('choose_mode', lang)}"
    await message.edit_text(title, reply_markup=builder.as_markup())
    await state.set_state(QuizStates.choosing_mode)

async def show_topic_menu(message: types.Message, state: FSMContext):
    data = await state.get_data()
    lang = data["lang"]
    builder = InlineKeyboardBuilder()
    for key, cnt in topic_counts(lang, data["ruleset"], data.get("kind")).items():
        builder.row(types.InlineKeyboardButton(
            text=f"{TOPICS[key][lang]} ({cnt})", callback_data=f"topic_{key}"))
    builder.row(types.InlineKeyboardButton(text=t("back", lang), callback_data="back_mode"))
    await message.edit_text(t("choose_topic", lang), reply_markup=builder.as_markup())
    await state.set_state(QuizStates.choosing_topic)

async def after_lang(message: types.Message, state: FSMContext):
    """После выбора языка: если набор правил один — пропускаем этот шаг."""
    lang = (await state.get_data())["lang"]
    rulesets = available_rulesets(lang)
    if len(rulesets) == 1:
        await state.update_data(ruleset=rulesets[0])
        await after_ruleset(message, state)
    else:
        await show_ruleset_menu(message, state)

async def after_ruleset(message: types.Message, state: FSMContext):
    """После выбора набора правил: если видов вопросов меньше двух — пропускаем меню части."""
    data = await state.get_data()
    await state.update_data(kind=None, mode=None, topic=None)
    if len(available_kinds(data["lang"], data["ruleset"])) > 1:
        await show_kind_menu(message, state)
    else:
        await show_mode_menu(message, state)

async def start_quiz(message: types.Message, state: FSMContext):
    data = await state.get_data()
    pool = build_pool(data["lang"], data["ruleset"], data.get("topic"), data.get("kind"))
    if not pool:
        await message.edit_text(t("no_questions", data["lang"]))
        return
    await state.update_data(questions=pool, current_idx=0, score=0)
    await send_question(message, state)

# --- ХЕНДЛЕРЫ ---

@dp.message(Command("start"))
async def cmd_start(message: types.Message, state: FSMContext):
    await show_lang_menu(message, state, edit=False)
    await state.update_data(show_welcome=True)  # приветствие показываем только после /start

@dp.callback_query(F.data == "welcome_back")
async def welcome_back(callback: types.CallbackQuery, state: FSMContext):
    await callback.answer()
    await show_lang_menu(callback.message, state)
    await state.update_data(show_welcome=True)

@dp.callback_query(F.data == "begin")
async def begin_handler(callback: types.CallbackQuery, state: FSMContext):
    await callback.answer()
    await after_lang(callback.message, state)

async def show_welcome(message: types.Message, state: FSMContext):
    lang = (await state.get_data())["lang"]
    bot_name = (await bot.me()).full_name
    template = WELCOME_RU if lang == "ru" else WELCOME_EN
    builder = InlineKeyboardBuilder()
    builder.row(types.InlineKeyboardButton(text="▶️ Начать" if lang == "ru" else "▶️ Start", callback_data="begin"))
    builder.row(types.InlineKeyboardButton(text=t("back", lang), callback_data="welcome_back"))
    await message.edit_text(
        template.format(bot_name=bot_name),
        reply_markup=builder.as_markup(),
        link_preview_options=types.LinkPreviewOptions(is_disabled=True),
    )

@dp.callback_query(F.data == "menu")
async def menu_handler(callback: types.CallbackQuery, state: FSMContext):
    await callback.answer()
    await show_lang_menu(callback.message, state)

@dp.callback_query(F.data.startswith("lang_"), QuizStates.choosing_lang)
async def select_lang(callback: types.CallbackQuery, state: FSMContext):
    lang = callback.data.split("_")[1]
    if lang not in QUESTIONS or not QUESTIONS[lang]:
        await callback.answer(t("no_questions", "ru"), show_alert=True)
        return
    welcome = (await state.get_data()).get("show_welcome")
    await state.update_data(lang=lang, ruleset=None, kind=None, mode=None, topic=None, show_welcome=False)
    await callback.answer()
    if welcome:
        await show_welcome(callback.message, state)
    else:
        await after_lang(callback.message, state)

@dp.callback_query(F.data.startswith("rs_"), QuizStates.choosing_ruleset)
async def select_ruleset(callback: types.CallbackQuery, state: FSMContext):
    lang = (await state.get_data())["lang"]
    key = callback.data[len("rs_"):]
    if key not in available_rulesets(lang):
        await callback.answer(t("no_questions", lang), show_alert=True)
        return
    await state.update_data(ruleset=key)
    await callback.answer()
    await after_ruleset(callback.message, state)

@dp.callback_query(F.data.startswith("kind_"), QuizStates.choosing_kind)
async def select_kind(callback: types.CallbackQuery, state: FSMContext):
    data = await state.get_data()
    key = callback.data[len("kind_"):]
    if key not in available_kinds(data["lang"], data["ruleset"]):
        await callback.answer(t("no_questions", data["lang"]), show_alert=True)
        return
    await state.update_data(kind=key, mode=None, topic=None)
    await callback.answer()
    await show_mode_menu(callback.message, state)

@dp.callback_query(F.data == "mode_general", QuizStates.choosing_mode)
async def select_general(callback: types.CallbackQuery, state: FSMContext):
    await state.update_data(mode="general", topic=None)
    await callback.answer()
    await start_quiz(callback.message, state)

@dp.callback_query(F.data == "mode_topic", QuizStates.choosing_mode)
async def select_topic_mode(callback: types.CallbackQuery, state: FSMContext):
    await state.update_data(mode="topic")
    await callback.answer()
    await show_topic_menu(callback.message, state)

@dp.callback_query(F.data.startswith("topic_"), QuizStates.choosing_topic)
async def select_topic(callback: types.CallbackQuery, state: FSMContext):
    data = await state.get_data()
    key = callback.data[len("topic_"):]
    if key not in topic_counts(data["lang"], data["ruleset"], data.get("kind")):
        await callback.answer(t("no_questions", data["lang"]), show_alert=True)
        return
    await state.update_data(topic=key)
    await callback.answer()
    await start_quiz(callback.message, state)

@dp.callback_query(F.data == "back_lang")
async def back_to_lang(callback: types.CallbackQuery, state: FSMContext):
    await callback.answer()
    await show_lang_menu(callback.message, state)

@dp.callback_query(F.data == "back_ruleset")
async def back_to_ruleset(callback: types.CallbackQuery, state: FSMContext):
    await callback.answer()
    lang = (await state.get_data())["lang"]
    if len(available_rulesets(lang)) == 1:
        await show_lang_menu(callback.message, state)
    else:
        await show_ruleset_menu(callback.message, state)

@dp.callback_query(F.data == "back_kind")
async def back_to_kind(callback: types.CallbackQuery, state: FSMContext):
    """Назад из меню типа теста: к меню части (если оно было) или к набору правил."""
    data = await state.get_data()
    if len(available_kinds(data["lang"], data["ruleset"])) > 1:
        await callback.answer()
        await show_kind_menu(callback.message, state)
    else:
        await back_to_ruleset(callback, state)

@dp.callback_query(F.data == "back_mode")
async def back_to_mode(callback: types.CallbackQuery, state: FSMContext):
    await callback.answer()
    await show_mode_menu(callback.message, state)

@dp.callback_query(F.data == "again")
async def again_handler(callback: types.CallbackQuery, state: FSMContext):
    """Повтор теста с теми же настройками (язык/набор правил/тема)."""
    data = await state.get_data()
    await callback.answer()
    if not data.get("lang") or not data.get("ruleset"):
        await show_lang_menu(callback.message, state)
        return
    await start_quiz(callback.message, state)

async def send_question(message: types.Message, state: FSMContext):
    data = await state.get_data()
    q_idx = data['current_idx']
    questions = data['questions']
    lang = data['lang']

    if q_idx < len(questions):
        question = questions[q_idx]

        # Перемешиваем варианты
        options = list(question['options'])
        random.shuffle(options)

        # Сохраняем перемешанные варианты, чтобы знать, под какой буквой какой ответ
        await state.update_data(current_options=options)

        # Формируем текст вопроса и список вариантов A, B, C...
        labels = ["A", "B", "C", "D"]
        options_text = ""
        builder = InlineKeyboardBuilder()

        for i, opt in enumerate(options):
            label = labels[i]
            options_text += f"**{label})** {opt}\n"
            # В кнопку кладем только индекс '0', '1'...
            builder.add(types.InlineKeyboardButton(text=label, callback_data=f"ans_{i}"))

        builder.adjust(2) # Кнопки по 2 в ряд (A B / C D)

        header = "Вопрос" if lang == "ru" else "Question"
        parts = [RULESETS[data['ruleset']][lang]]
        if data.get('kind'):
            parts.append(KINDS[data['kind']][lang])
        if data.get('topic'):
            parts.append(TOPICS[data['topic']][lang])
        scope = " · ".join(parts)
        text = f"_{scope}_\n❓ **{header} {q_idx + 1}/{len(questions)}**\n\n{question['text']}\n\n{options_text}"

        await message.edit_text(text, reply_markup=builder.as_markup(), parse_mode="Markdown")
        await state.set_state(QuizStates.in_progress)
    else:
        # Финал
        score, total = data['score'], len(questions)
        msg = f"🏆 Результат: {score}/{total}" if lang == "ru" else f"🏆 Result: {score}/{total}"
        builder = InlineKeyboardBuilder()
        builder.row(types.InlineKeyboardButton(text=t("again", lang), callback_data="again"))
        builder.row(types.InlineKeyboardButton(text=t("menu", lang), callback_data="menu"))
        await message.edit_text(msg, reply_markup=builder.as_markup())
        # Сохраняем настройки (lang, ruleset, topic) для кнопки "Ещё раз"
        await state.set_state(None)

@dp.callback_query(F.data.startswith("ans_"), QuizStates.in_progress)
async def handle_answer(callback: types.CallbackQuery, state: FSMContext):
    data = await state.get_data()
    lang, q_idx = data['lang'], data['current_idx']
    question = data['questions'][q_idx]

    # Получаем выбранный вариант через индекс
    ans_idx = int(callback.data.split("_")[1])
    user_ans = data['current_options'][ans_idx]

    is_correct = user_ans == question['correct']

    if is_correct:
        await state.update_data(score=data['score'] + 1)
        res_text = "✅ Верно!" if lang == "ru" else "✅ Correct!"
    else:
        res_text = f"❌ Ошибка!\nОжидалось: {question['correct']}" if lang == "ru" else f"❌ Wrong!\nExpected: {question['correct']}"

    note_text = f"\n\n📖 {question['note']}" if question.get('note') else ""

    # Оставляем вопрос и варианты на экране, помечая верный ответ и выбор пользователя.
    # Без parse_mode: текст заметок/ответов может содержать символы разметки.
    labels = ["A", "B", "C", "D"]
    options_text = ""
    for i, opt in enumerate(data['current_options']):
        if opt == question['correct']:
            mark = "✅"
        elif i == ans_idx:
            mark = "❌"
        else:
            mark = "▫️"
        options_text += f"{mark} {labels[i]}) {opt}\n"

    header = "Вопрос" if lang == "ru" else "Question"
    q_text = f"❓ {header} {q_idx + 1}/{len(data['questions'])}\n\n{question['text']}\n\n{options_text}"

    builder = InlineKeyboardBuilder()
    btn_text = "Далее ➡️" if lang == "ru" else "Next ➡️"
    builder.add(types.InlineKeyboardButton(text=btn_text, callback_data="next_q"))

    await state.set_state(QuizStates.answered)
    await callback.message.edit_text(f"{q_text}\n{res_text}{note_text}", reply_markup=builder.as_markup())
    await callback.answer()

@dp.callback_query(F.data == "next_q", QuizStates.answered)
async def next_handler(callback: types.CallbackQuery, state: FSMContext):
    data = await state.get_data()
    await state.update_data(current_idx=data['current_idx'] + 1)
    await callback.answer()
    await send_question(callback.message, state)

async def main():
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())