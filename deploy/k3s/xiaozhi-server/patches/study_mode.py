"""学习模式：由服务端驱动听写。

设备只是普通客户端。服务端自己完成"取词 -> 取音频 -> 播放"，音频走 TTS 管线
（`ContentType.FILE`，由 TTS provider 转成 Opus 帧并处理设备状态），不经过大模型。
因此听写期间：

* 不可能寒暄、编词表、承诺"读两遍"；
* 不可能触发 play_music / change_role 这类服务端工具；
* 只有白名单命令会得到响应，其他输入只会回一句"请专注学习"（限流）。

命令白名单：
    开始语文听写 / 开始英语听写
    下一个 / 上一个 / 再播放一遍 / 听写完成 / 听写结束

可调项（环境变量）：
    STUDY_API_BASE      学习后端地址，默认集群内 Service
    STUDY_REPEAT_TIMES  每个词播放遍数，默认 3
    STUDY_GAP_SECONDS   遍间隔秒数，默认 2
    STUDY_IDLE_SECONDS  多久没有命令就自动结束，默认 180
"""

import asyncio
import json
import os
import re
import time
import tempfile
import urllib.request

from core.handle.sendAudioHandle import send_stt_message
from core.providers.tts.dto.dto import ContentType, SentenceType, TTSMessageDTO

TAG = "study_mode"

STUDY_API_BASE = os.environ.get("STUDY_API_BASE", "http://10.43.238.5").rstrip("/")
REPEAT_TIMES = max(1, int(os.environ.get("STUDY_REPEAT_TIMES", "3")))
GAP_SECONDS = max(0.0, float(os.environ.get("STUDY_GAP_SECONDS", "2")))
IDLE_SECONDS = max(30, int(os.environ.get("STUDY_IDLE_SECONDS", "180")))
MAX_ITEMS = 25
REMIND_TEXT = "当前在学习中，请专注学习"
REMIND_COOLDOWN = 15.0

START_WORDS = ("开始语文听写", "语文听写", "开始英语听写", "英语听写", "开始听写")

COMMANDS = (
    (("听写完成", "听写结束", "结束听写", "写完了"), "stop"),
    (("再播放一遍", "再读一遍", "重复一遍", "再放一遍"), "repeat"),
    (("下一个", "下一条", "下一个词", "下一题"), "next"),
    (("上一个", "上一条", "上一个词"), "prev"),
)

_PUNCT = re.compile(r"[\s。，、！？,.!?\"'“”‘’：:；;]")


# --------------------------------------------------------------------------
# 小工具
# --------------------------------------------------------------------------
def _normalize(text):
    return _PUNCT.sub("", text or "")


def _http_get(url):
    with urllib.request.urlopen(url, timeout=8) as response:
        return response.read()


def _next_sentence_id(conn):
    conn.study_sid = getattr(conn, "study_sid", 0) + 1
    return f"study-{conn.study_sid}"


def _duration_seconds(path):
    try:
        from pydub import AudioSegment

        return AudioSegment.from_file(path).duration_seconds
    except Exception:  # noqa: BLE001 - 估不准就按 1.2 秒处理
        return 1.2


def _safe_unlink(path):
    try:
        if path and os.path.exists(path):
            os.unlink(path)
    except OSError:
        pass


# --------------------------------------------------------------------------
# TTS 管线投递
# --------------------------------------------------------------------------
def _enqueue_file(conn, path, sentence_type):
    conn.client_abort = False
    conn.tts.tts_text_queue.put(
        TTSMessageDTO(
            sentence_id=_next_sentence_id(conn),
            sentence_type=sentence_type,
            content_type=ContentType.FILE,
            content_file=path,
        )
    )


def _enqueue_end(conn):
    conn.tts.tts_text_queue.put(
        TTSMessageDTO(
            sentence_id=_next_sentence_id(conn),
            sentence_type=SentenceType.LAST,
            content_type=ContentType.ACTION,
        )
    )


def _speak_text(conn, text):
    """让 TTS 念一句话（用于提示与结束语）。"""
    conn.client_abort = False
    conn.tts.tts_text_queue.put(
        TTSMessageDTO(
            sentence_id=_next_sentence_id(conn),
            sentence_type=SentenceType.FIRST,
            content_type=ContentType.TEXT,
            content_detail=text,
        )
    )
    conn.tts.tts_text_queue.put(
        TTSMessageDTO(
            sentence_id=_next_sentence_id(conn),
            sentence_type=SentenceType.LAST,
            content_type=ContentType.ACTION,
        )
    )


# --------------------------------------------------------------------------
# 队列与音频
# --------------------------------------------------------------------------
async def _fetch_queue(subject):
    url = f"{STUDY_API_BASE}/api/vocab/dictation?subject={subject}&scope=new"
    raw = await asyncio.to_thread(_http_get, url)
    items = json.loads(raw.decode("utf-8")).get("items", [])
    return items[:MAX_ITEMS]


async def _download_word(subject, item_id):
    url = f"{STUDY_API_BASE}/api/eink/audio?subject={subject}&id={item_id}"
    raw = await asyncio.to_thread(_http_get, url)
    handle, path = tempfile.mkstemp(suffix=".ogg")
    with os.fdopen(handle, "wb") as file:
        file.write(raw)
    return path


# --------------------------------------------------------------------------
# 播放
# --------------------------------------------------------------------------
async def _play_current(conn, token):
    items = getattr(conn, "study_items", [])
    index = getattr(conn, "study_index", 0)
    if not items or index >= len(items):
        return

    item = items[index]
    try:
        path = await _download_word(conn.study_subject, item["itemId"])
    except Exception as exc:  # noqa: BLE001
        conn.logger.bind(tag=TAG).warning(f"学习模式：取音频失败 {exc}")
        return

    duration = _duration_seconds(path)
    for round_index in range(REPEAT_TIMES):
        if getattr(conn, "study_token", None) != token or not getattr(conn, "study_mode", False):
            _safe_unlink(path)
            return
        _enqueue_file(
            conn, path, SentenceType.FIRST if round_index == 0 else SentenceType.MIDDLE
        )
        conn.logger.bind(tag=TAG).info(
            f"学习模式：播放第 {index + 1}/{len(items)} 个词（{item.get('prompt', '')}），"
            f"第 {round_index + 1}/{REPEAT_TIMES} 遍"
        )
        if round_index + 1 < REPEAT_TIMES:
            await asyncio.sleep(duration + GAP_SECONDS)

    _enqueue_end(conn)
    # 留足时间给 TTS provider 读完文件
    asyncio.get_running_loop().call_later(30, _safe_unlink, path)


def _launch(conn):
    conn.study_token = getattr(conn, "study_token", 0) + 1
    token = conn.study_token
    previous = getattr(conn, "study_task", None)
    if previous and not previous.done():
        previous.cancel()
    conn.study_task = asyncio.create_task(_play_current(conn, token))


# --------------------------------------------------------------------------
# 会话控制
# --------------------------------------------------------------------------
async def _stop(conn, speak=None):
    conn.study_mode = False
    conn.study_token = getattr(conn, "study_token", 0) + 1
    task = getattr(conn, "study_task", None)
    if task and not task.done():
        task.cancel()
    conn.study_task = None
    # 恢复唤醒词的开场白（学习模式下被临时关掉了）
    if hasattr(conn, "study_saved_greeting"):
        try:
            conn.config["enable_greeting"] = conn.study_saved_greeting
        except Exception:  # noqa: BLE001
            pass
        del conn.study_saved_greeting
    if speak:
        _speak_text(conn, speak)


async def _start(conn, subject, text):
    try:
        items = await _fetch_queue(subject)
    except Exception as exc:  # noqa: BLE001
        conn.logger.bind(tag=TAG).warning(f"学习模式：拉取队列失败 {exc}")
        _speak_text(conn, "现在拿不到听写内容，请稍后再试")
        return

    if not items:
        conn.logger.bind(tag=TAG).warning("学习模式：听写队列为空")
        _speak_text(conn, "今天没有要听写的词")
        return

    await _stop(conn)
    conn.study_mode = True
    conn.study_subject = subject
    conn.study_items = items
    conn.study_index = 0
    conn.study_sid = 0
    conn.study_last_active = time.time()

    # 学习模式下唤醒词不应再有开场白，否则等于"回应"了唤醒
    if not hasattr(conn, "study_saved_greeting"):
        try:
            conn.study_saved_greeting = conn.config.get("enable_greeting", True)
            conn.config["enable_greeting"] = False
        except Exception:  # noqa: BLE001
            pass

    conn.logger.bind(tag=TAG).info(
        f"学习模式：开始 {subject} 听写，共 {len(items)} 个词，每词 {REPEAT_TIMES} 遍"
    )
    await send_stt_message(conn, text)
    _launch(conn)

    if getattr(conn, "study_watchdog", None) is None or conn.study_watchdog.done():
        conn.study_watchdog = asyncio.create_task(_watchdog(conn, conn.study_token))


async def _advance(conn, delta):
    items = getattr(conn, "study_items", [])
    if not items:
        return
    index = getattr(conn, "study_index", 0) + delta
    if index >= len(items):
        conn.logger.bind(tag=TAG).info("学习模式：已经是最后一个词")
        await _stop(conn, speak="听写结束")
        return
    conn.study_index = max(0, index)
    conn.study_last_active = time.time()
    _launch(conn)


async def _watchdog(conn, token):
    """长时间没有命令就自动结束，避免孩子走开后设备一直处于学习模式。"""
    while getattr(conn, "study_mode", False) and getattr(conn, "study_token", None) == token:
        await asyncio.sleep(5)
        if time.time() - getattr(conn, "study_last_active", 0) > IDLE_SECONDS:
            conn.logger.bind(tag=TAG).info("学习模式：超时，自动结束")
            await _stop(conn, speak="听写结束")
            return


# --------------------------------------------------------------------------
# 入口
# --------------------------------------------------------------------------
def _detect_subject(normalized):
    if "英语" in normalized or "english" in normalized:
        return "english"
    return "chinese"


def _is_finish_phrase(normalized):
    return any(word in normalized for word in ("听写完成", "听写结束", "结束听写", "写完了"))


async def handle_study_command(conn, text):
    """True 表示这句话已被学习模式消费，不能再进入大模型。"""
    normalized = _normalize(text)
    if not normalized:
        return False

    # 学习模式内：先认命令，认不出就当噪声处理（绝不进入大模型）
    if getattr(conn, "study_mode", False):
        action = None
        for words, name in COMMANDS:
            if any(word in normalized for word in words):
                action = name
                break

        if action is None:
            now = time.time()
            if now - getattr(conn, "study_last_remind", 0) > REMIND_COOLDOWN:
                conn.study_last_remind = now
                _speak_text(conn, REMIND_TEXT)
            conn.logger.bind(tag=TAG).info(f"学习模式：忽略非命令输入「{text}」")
            return True

        conn.study_last_active = time.time()
        await send_stt_message(conn, text)

        if action == "stop":
            conn.logger.bind(tag=TAG).info("学习模式：结束听写")
            await _stop(conn, speak="听写结束")
        elif action == "next":
            await _advance(conn, 1)
        elif action == "prev":
            await _advance(conn, -1)
        elif action == "repeat":
            _launch(conn)
        return True

    # 不在学习模式：只要出现"听写"且不是结束语义，就当作开始听写。
    # ASR 的说法很不固定（"开始语文听写""听写语文""来听写吧"），按关键词判断更稳。
    if "听写" in normalized and not _is_finish_phrase(normalized):
        await _start(conn, _detect_subject(normalized), text)
        return True

    return False
