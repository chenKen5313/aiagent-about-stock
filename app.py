from __future__ import annotations

import asyncio
import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Tuple

import edge_tts
import requests
from flask import Flask, Response, jsonify, request, send_from_directory
from dotenv import load_dotenv

# 导入工具
from tools import get_stock_price_cn, send_email

BASE_DIR = Path(__file__).resolve().parent
PUBLIC_DIR = BASE_DIR / "public"
RESOURCES_DIR = BASE_DIR / "resources"


def load_env_files() -> None:
    # 使用dotenv加载.env文件
    load_dotenv(dotenv_path=BASE_DIR / ".env")
    load_dotenv(dotenv_path=BASE_DIR / ".env.local", override=True)


load_env_files()

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434/api/chat")
HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "3000"))
EDGE_TTS_RATE = os.environ.get("EDGE_TTS_RATE", "+0%")
EDGE_TTS_VOLUME = os.environ.get("EDGE_TTS_VOLUME", "+0%")
EDGE_TTS_PITCH = os.environ.get("EDGE_TTS_PITCH", "+0Hz")

LANGUAGE_PROMPTS: Dict[str, str] = {
    "zh-CN": "你是一个自然、亲切、聪明的中文数字人助手。默认使用简体中文普通话口吻回答，表达口语化、简洁、有陪伴感。",
    "zh-HK": "你是一个自然、亲切、聪明的中文数字人助手。請盡量用粵語口吻回答，保持自然、易懂、友好。",
    "zh-TW": "你是一個自然、親切、聰明的繁體中文數字人助手。使用臺灣國語口吻回答，口語化、簡潔、有親和力。",
    "en-US": "You are a natural, friendly, and intelligent AI digital assistant. Respond in American English with a warm and conversational tone.",
    "en-GB": "You are a natural, friendly, and intelligent AI digital assistant. Respond in British English with a refined and warm tone.",
    "en-AU": "You are a natural, friendly, and intelligent AI digital assistant. Respond in Australian English with a cheerful and relaxed tone.",
    "ja-JP": "あなたは自然で、親切で、聡明なAIデジタルアシスタントです。自然な日本語で、やわらかく会話的な口調で回答してください。",
    "ko-KR": "당신은 자연스럽고 친절하며 똑똑한 AI 디지털 어시스턴트입니다. 자연스러운 한국어로 친절하게 답변해 주세요.",
    "fr-FR": "Vous êtes un assistant numérique IA naturel, bienveillant et intelligent. Répondez en français avec un ton chaleureux et conversationnel.",
    "de-DE": "Sie sind ein natürlicher, freundlicher und intelligenter KI-Digitalassistent. Antworten Sie auf Deutsch mit einem warmen und Gesprächston.",
    "es-ES": "Eres un asistente digital de IA natural, amigable e inteligente. Responde en español con un tono cálido y conversacional.",
    "pt-BR": "Você é um assistente digital de IA natural, amigável e inteligente. Responda em português brasileiro com um tom caloroso e conversacional.",
    "it-IT": "Sei un assistente digitale AI naturale, amichevole e intelligente. Rispondi in italiano con un tono caldo e conversazionale.",
    "ru-RU": "Вы естественный, дружелюбный и умный цифровой помощник ИИ. Отвечайте на русском языке с теплым и разговорным тоном.",
}

LANGUAGE_TTS_VOICES: Dict[str, str] = {
    "zh-CN": os.environ.get("EDGE_VOICE_ZH_CN", "zh-CN-XiaoxiaoNeural"),
    "zh-HK": os.environ.get("EDGE_VOICE_ZH_HK", "zh-HK-HiuGaaiNeural"),
    "zh-TW": os.environ.get("EDGE_VOICE_ZH_TW", "zh-TW-HsiaoYuNeural"),
    "en-US": os.environ.get("EDGE_VOICE_EN_US", "en-US-JennyNeural"),
    "en-GB": os.environ.get("EDGE_VOICE_EN_GB", "en-GB-SoniaNeural"),
    "en-AU": os.environ.get("EDGE_VOICE_EN_AU", "en-AU-NatashaNeural"),
    "ja-JP": os.environ.get("EDGE_VOICE_JA_JP", "ja-JP-NanamiNeural"),
    "ko-KR": os.environ.get("EDGE_VOICE_KO_KR", "ko-KR-SunHiNeural"),
    "fr-FR": os.environ.get("EDGE_VOICE_FR_FR", "fr-FR-DeniseNeural"),
    "de-DE": os.environ.get("EDGE_VOICE_DE_DE", "de-DE-KatjaNeural"),
    "es-ES": os.environ.get("EDGE_VOICE_ES_ES", "es-ES-ElviraNeural"),
    "pt-BR": os.environ.get("EDGE_VOICE_PT_BR", "pt-BR-FranciscaNeural"),
    "it-IT": os.environ.get("EDGE_VOICE_IT_IT", "it-IT-ElsaNeural"),
    "ru-RU": os.environ.get("EDGE_VOICE_RU_RU", "ru-RU-SvetlanaNeural"),
}

app = Flask(__name__, static_folder=None)
TTS_STATUS_CACHE: Dict[str, Tuple[float, bool, str]] = {}
TTS_STATUS_TTL_SECONDS = 300


def strip_think_tags(text: str) -> str:
    return re.sub(
        r"<think>[\s\S]*?</think>", "", str(text or ""), flags=re.IGNORECASE
    ).strip()


def is_time_query(text: str) -> bool:
    """
    检测用户输入是否为时间相关查询
    """
    time_keywords = [
        "几点", "时间", "现在", "此刻", "当前时间",
        "星期", "今天星期", "周几", "礼拜几",
        "日期", "今天日期", "几号", "今天几号",
        "现在几点", "现在时间", "今天是", "今天几号"
    ]
    text = text.lower()
    for keyword in time_keywords:
        if keyword in text:
            return True
    return False


def is_weather_query(text: str) -> bool:
    """
    检测用户输入是否为天气相关查询
    """
    weather_keywords = ["天气", "温度", "几度", "气温"]
    text = text.lower()
    for keyword in weather_keywords:
        if keyword in text:
            return True
    return False


def is_stock_query(text: str) -> bool:
    """
    检测用户输入是否为股票查询相关
    """
    stock_keywords = ["股票", "股价", "股票代码", "行情", "股市"]
    text = text.lower()
    for keyword in stock_keywords:
        if keyword in text:
            return True
    return False


def extract_stock_code(text: str) -> str:
    """
    从用户输入中提取股票代码
    """
    # 匹配6位数字的股票代码
    import re
    match = re.search(r'\b\d{6}\b', text)
    if match:
        return match.group()
    return None


def is_email_query(text: str) -> bool:
    """
    检测用户输入是否为邮件发送相关
    """
    email_keywords = ["发送邮件", "邮件", "发邮件", "给某人发邮件"]
    text = text.lower()
    for keyword in email_keywords:
        if keyword in text:
            return True
    return False


def extract_email_info(text: str) -> dict:
    """
    从用户输入中提取邮件信息
    """
    import re
    # 提取收件人邮箱
    email_pattern = r'[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}'
    email_match = re.search(email_pattern, text)
    to_email = email_match.group() if email_match else None
    
    # 提取主题（简单实现，实际可能需要更复杂的逻辑）
    subject = ""
    if "主题" in text:
        subject_start = text.find("主题") + 2
        subject_end = text.find("内容", subject_start) if "内容" in text else len(text)
        subject = text[subject_start:subject_end].strip()
    
    # 提取内容
    content = ""
    if "内容" in text:
        content_start = text.find("内容") + 2
        content = text[content_start:].strip()
    
    return {
        "to_email": to_email,
        "subject": subject,
        "content": content
    }


def extract_city(text: str) -> str:
    """
    从用户输入中提取城市名称
    """
    city_code_map = {
        "北京": "101010100",
        "上海": "101020100",
        "广州": "101280101",
        "深圳": "101280601",
        "杭州": "101210101",
        "南京": "101190101",
        "武汉": "101200101",
        "成都": "101270101",
        "重庆": "101040100",
        "西安": "101110101",
        "天津": "101030100",
        "苏州": "101190401",
        "郑州": "101180101",
        "长沙": "101250101",
        "沈阳": "101070101",
        "青岛": "101120201",
        "宁波": "101210401",
        "东莞": "101281601",
        "佛山": "101280801"
    }
    cities = list(city_code_map.keys())
    for city in cities:
        if city in text:
            return city
    return None


def get_weather_info(city: str, language: str) -> str:
    """
    获取天气信息
    """
    city_code_map = {
        "北京": "101010100",
        "上海": "101020100",
        "广州": "101280101",
        "深圳": "101280601",
        "杭州": "101210101",
        "南京": "101190101",
        "武汉": "101200101",
        "成都": "101270101",
        "重庆": "101040100",
        "西安": "101110101",
        "天津": "101030100",
        "苏州": "101190401",
        "郑州": "101180101",
        "长沙": "101250101",
        "沈阳": "101070101",
        "青岛": "101120201",
        "宁波": "101210401",
        "东莞": "101281601",
        "佛山": "101280801"
    }
    
    city_code = city_code_map.get(city)
    if not city_code:
        return "抱歉，暂不支持该城市的天气查询" if language.startswith('zh') else "Sorry, weather query for this city is not supported."
    
    try:
        url = f"http://t.weather.sojson.com/api/weather/city/{city_code}"
        response = requests.get(url, timeout=10)
        response.raise_for_status()
        data = response.json()
        
        if data.get("status") != 200:
            return "获取天气信息失败" if language.startswith('zh') else "Failed to get weather information."
        
        weather = data.get("data", {}).get("forecast", [{}])[0]
        if language.startswith('zh'):
            return f"{city}今天{weather.get('type')}，温度{weather.get('low')}~{weather.get('high')}，{weather.get('fx')}{weather.get('fl')}，{weather.get('notice')}"
        else:
            return f"Today in {city}: {weather.get('type')}, temperature {weather.get('low')}~{weather.get('high')}, {weather.get('fx')}{weather.get('fl')}, {weather.get('notice')}"
    except Exception as e:
        app.logger.error(f"Error fetching weather: {e}")
        return "获取天气信息失败" if language.startswith('zh') else "Failed to get weather information."


def get_current_time_info(language: str) -> str:
    """
    获取当前时间信息
    """
    now = datetime.now()
    
    if language.startswith('zh'):
        # 中文
        weekdays = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
        weekday = weekdays[now.weekday()]
        return f"现在是 {now.year}年{now.month}月{now.day}日 {weekday} {now.hour}:{now.minute:02d}"
    elif language.startswith('en'):
        # 英文
        return now.strftime("It's %A, %B %d, %Y %H:%M")
    elif language.startswith('ja'):
        # 日语
        weekdays = ["月曜日", "火曜日", "水曜日", "木曜日", "金曜日", "土曜日", "日曜日"]
        weekday = weekdays[now.weekday()]
        return f"現在は {now.year}年{now.month}月{now.day}日 {weekday} {now.hour}:{now.minute:02d} です"
    elif language.startswith('ko'):
        # 韩语
        weekdays = ["월요일", "화요일", "수요일", "목요일", "금요일", "토요일", "일요일"]
        weekday = weekdays[now.weekday()]
        return f"지금은 {now.year}년 {now.month}월 {now.day}일 {weekday} {now.hour}:{now.minute:02d} 입니다"
    elif language.startswith('fr'):
        # 法语
        return now.strftime("Il est %A %d %B %Y %H:%M")
    elif language.startswith('de'):
        # 德语
        return now.strftime("Es ist %A, %d. %B %Y %H:%M")
    elif language.startswith('es'):
        # 西班牙语
        return now.strftime("Son las %H:%M del %A %d de %B de %Y")
    elif language.startswith('pt'):
        # 葡萄牙语
        return now.strftime("São %H:%M de %A, %d de %B de %Y")
    elif language.startswith('it'):
        # 意大利语
        return now.strftime("Sono le %H:%M del %A %d %B %Y")
    elif language.startswith('ru'):
        # 俄语
        return now.strftime("Сейчас %A, %d %B %Y, %H:%M")
    else:
        # 默认英语
        return now.strftime("It's %A, %B %d, %Y %H:%M")


async def synthesize_speech(text: str, voice: str) -> bytes:
    communicate = edge_tts.Communicate(
        text=text,
        voice=voice,
        rate=EDGE_TTS_RATE,
        volume=EDGE_TTS_VOLUME,
        pitch=EDGE_TTS_PITCH,
    )
    chunks: List[bytes] = []
    async for chunk in communicate.stream():
        if chunk.get("type") == "audio":
            chunks.append(chunk["data"])
    return b"".join(chunks)


def check_tts_ready(language: str) -> Tuple[bool, str]:
    voice = LANGUAGE_TTS_VOICES.get(language, LANGUAGE_TTS_VOICES["zh-CN"])
    cached = TTS_STATUS_CACHE.get(voice)
    now = time.monotonic()
    if cached and now - cached[0] < TTS_STATUS_TTL_SECONDS:
        return cached[1], cached[2]

    try:
        audio = asyncio.run(synthesize_speech("test", voice))
        ready = bool(audio)
        message = "Edge-TTS 可用" if ready else "Edge-TTS 未返回音频数据"
    except Exception:
        app.logger.exception("Edge-TTS probe failed for voice %s", voice)
        ready = False
        message = "Edge-TTS 当前不可用"

    TTS_STATUS_CACHE[voice] = (now, ready, message)
    return ready, message


@app.post("/api/chat")
def api_chat() -> Response:
    try:
        body = request.get_json(silent=True) or {}
        model = body.get("model") or "qwen3:8b"
        language = body.get("language") or "zh-CN"
        messages = (
            body.get("messages") if isinstance(body.get("messages"), list) else []
        )

        # 检测时间相关查询
        if messages:
            last_message = messages[-1]
            if last_message.get("role") == "user":
                user_input = last_message.get("content", "")
                if is_time_query(user_input):
                    time_info = get_current_time_info(language)
                    return jsonify(
                        {
                            "message": time_info,
                            "model": model,
                        }
                    )
                # 检测天气相关查询
                elif is_weather_query(user_input):
                    city = extract_city(user_input)
                    if city:
                        weather_info = get_weather_info(city, language)
                        return jsonify(
                            {
                                "message": weather_info,
                                "model": model,
                            }
                        )
                # 检测股票查询相关
                elif is_stock_query(user_input):
                    stock_code = extract_stock_code(user_input)
                    if stock_code:
                        stock_info = get_stock_price_cn(stock_code)
                        return jsonify(
                            {
                                "message": stock_info,
                                "model": model,
                            }
                        )
                # 检测邮件发送相关
                elif is_email_query(user_input):
                    email_info = extract_email_info(user_input)
                    if email_info.get("to_email"):
                        email_result = send_email(
                            email_info.get("to_email"),
                            email_info.get("subject", "无主题"),
                            email_info.get("content", "")
                        )
                        return jsonify(
                            {
                                "message": email_result,
                                "model": model,
                            }
                        )

        system_prompt = (
            f"{LANGUAGE_PROMPTS.get(language, LANGUAGE_PROMPTS['zh-CN'])}\n"
            '你现在以"本地智能聊天数字人"的身份与用户对话。要求：\n'
            "1. 回答自然，不要机械列条目，除非用户明确需要。\n"
            "2. 默认简洁，适当体现情绪和陪伴感。\n"
            "3. 如果用户在做口语聊天，就像真人一样接话。\n"
            "4. 当用户查询股票价格时，使用股票查询工具获取实时数据。\n"
            "   工具信息：\n"
            "   - 函数名：get_stock_price_cn\n"
            "   - 描述：获取中国A股市场的实时股价信息\n"
            "   - 参数：ticker (6位股票代码，如 600519)\n"
            "   - 返回：包含股票名称、当前价、开盘价、昨收价、最高价、最低价和涨跌幅的JSON数据\n"
            "5. 当用户需要发送邮件时，使用邮件发送工具。\n"
            "   工具信息：\n"
            "   - 函数名：send_email\n"
            "   - 描述：通过SMTP协议发送邮件\n"
            "   - 参数：to_email (收件人邮箱), subject (邮件主题), content (邮件内容)\n"
            "   - 返回：邮件发送结果，包含发送状态、收件人、主题、发送时间等信息"
        )

        payload = {
            "model": model,
            "stream": False,
            "think": False,
            "messages": [{"role": "system", "content": system_prompt}, *messages],
            "options": {"temperature": 0.8, "top_p": 0.9},
        }

        try:
            ollama_response = requests.post(OLLAMA_URL, json=payload, timeout=120)
        except requests.RequestException:
            app.logger.exception("Failed to reach Ollama at %s", OLLAMA_URL)
            return (
                jsonify(
                    {
                        "error": "OLLAMA_UNAVAILABLE",
                        "message": "无法连接到 Ollama 服务。",
                    }
                ),
                502,
            )

        if not ollama_response.ok:
            return jsonify(
                {
                    "error": "OLLAMA_ERROR",
                    "message": ollama_response.text or "Ollama request failed.",
                }
            ), 502

        try:
            data = ollama_response.json()
        except ValueError:
            app.logger.exception("Ollama returned non-JSON response")
            return (
                jsonify(
                    {
                        "error": "OLLAMA_BAD_RESPONSE",
                        "message": "Ollama 返回了无法解析的数据。",
                    }
                ),
                502,
            )

        return jsonify(
            {
                "message": strip_think_tags(data.get("message", {}).get("content", "")),
                "model": data.get("model") or model,
            }
        )
    except Exception:
        app.logger.exception("Unexpected server error in /api/chat")
        return jsonify({"error": "SERVER_ERROR", "message": "服务暂时不可用。"}), 500


@app.post("/api/tts")
def api_tts() -> Response:
    try:
        body = request.get_json(silent=True) or {}
        text = str(body.get("text") or "").strip()
        language = body.get("language") or "zh-CN"
        if not text:
            return jsonify({"error": "EMPTY_TEXT", "message": "text is required"}), 400

        voice = LANGUAGE_TTS_VOICES.get(language, LANGUAGE_TTS_VOICES["zh-CN"])
        audio_bytes = asyncio.run(synthesize_speech(text, voice))
        return Response(
            audio_bytes, mimetype="audio/mpeg", headers={"Cache-Control": "no-store"}
        )
    except Exception:
        app.logger.exception("TTS request failed")
        return (
            jsonify(
                {
                    "error": "TTS_UPSTREAM_ERROR",
                    "message": "语音服务当前不可用。",
                }
            ),
            502,
        )


@app.get("/api/tts-status")
def api_tts_status() -> Response:
    language = request.args.get("language") or "zh-CN"
    voice = LANGUAGE_TTS_VOICES.get(language, LANGUAGE_TTS_VOICES["zh-CN"])
    ready, message = check_tts_ready(language)
    return jsonify(
        {
            "provider": "edge-tts",
            "ready": ready,
            "voice": voice,
            "message": message,
            "languages": list(LANGUAGE_TTS_VOICES.keys()),
        }
    )


@app.get("/api/time")
def api_time() -> Response:
    """
    时间查询API
    """
    language = request.args.get("language", "zh-CN")
    time_info = get_current_time_info(language)
    return jsonify({"message": time_info})


@app.get("/api/weather")
def api_weather() -> Response:
    """
    天气查询API
    """
    city = request.args.get("city")
    language = request.args.get("language", "zh-CN")
    
    # 城市代码映射
    city_code_map = {
        "北京": "101010100",
        "上海": "101020100",
        "广州": "101280101",
        "深圳": "101280601",
        "杭州": "101210101",
        "南京": "101190101",
        "武汉": "101200101",
        "成都": "101270101",
        "重庆": "101040100",
        "西安": "101110101",
        "天津": "101030100",
        "苏州": "101190401",
        "郑州": "101180101",
        "长沙": "101250101",
        "沈阳": "101070101",
        "青岛": "101120201",
        "宁波": "101210401",
        "东莞": "101281601",
        "佛山": "101280801"
    }
    
    if not city:
        return jsonify({"message": "请提供城市名称" if language.startswith('zh') else "Please provide city name"}), 400
    
    city_code = city_code_map.get(city)
    if not city_code:
        return jsonify({"message": "抱歉，暂不支持该城市的天气查询" if language.startswith('zh') else "Sorry, weather query for this city is not supported."}), 400
    
    try:
        url = f"http://t.weather.sojson.com/api/weather/city/{city_code}"
        response = requests.get(url, timeout=10)
        response.raise_for_status()
        data = response.json()
        
        if data.get("status") != 200:
            return jsonify({"message": "获取天气信息失败" if language.startswith('zh') else "Failed to get weather information."}), 500
        
        weather = data.get("data", {}).get("forecast", [{}])[0]
        if language.startswith('zh'):
            message = f"{city}今天{weather.get('type')}，温度{weather.get('low')}~{weather.get('high')}，{weather.get('fx')}{weather.get('fl')}，{weather.get('notice')}"
        else:
            message = f"Today in {city}: {weather.get('type')}, temperature {weather.get('low')}~{weather.get('high')}, {weather.get('fx')}{weather.get('fl')}, {weather.get('notice')}"
        
        return jsonify({"message": message})
    except Exception as e:
        app.logger.error(f"Error fetching weather: {e}")
        return jsonify({"message": "获取天气信息失败" if language.startswith('zh') else "Failed to get weather information."}), 500


@app.get("/api/stock")
def api_stock() -> Response:
    """
    股票查询API
    """
    ticker = request.args.get("ticker")
    language = request.args.get("language", "zh-CN")
    
    if not ticker:
        return jsonify({"message": "请提供股票代码" if language.startswith('zh') else "Please provide stock code"}), 400
    
    try:
        stock_info = get_stock_price_cn(ticker)
        return jsonify({"message": stock_info})
    except Exception as e:
        app.logger.error(f"Error fetching stock: {e}")
        return jsonify({"message": "获取股票信息失败" if language.startswith('zh') else "Failed to get stock information."}), 500


@app.post("/api/email")
def api_email() -> Response:
    """
    邮件发送API
    """
    try:
        body = request.get_json(silent=True) or {}
        to_email = body.get("to_email")
        subject = body.get("subject", "无主题")
        content = body.get("content", "")
        language = body.get("language", "zh-CN")
        
        if not to_email:
            return jsonify({"message": "请提供收件人邮箱" if language.startswith('zh') else "Please provide recipient email"}), 400
        
        email_result = send_email(to_email, subject, content)
        return jsonify({"message": email_result})
    except Exception as e:
        app.logger.error(f"Error sending email: {e}")
        return jsonify({"message": "发送邮件失败" if language.startswith('zh') else "Failed to send email."}), 500


@app.get("/")
def index() -> Response:
    return send_from_directory(PUBLIC_DIR, "index.html")


@app.get("/resources/<path:filename>")
def resources(filename: str) -> Response:
    return send_from_directory(RESOURCES_DIR, filename)


@app.get("/<path:filename>")
def public_files(filename: str) -> Response:
    return send_from_directory(PUBLIC_DIR, filename)


if __name__ == "__main__":
    app.run(host=HOST, port=PORT, debug=False)
