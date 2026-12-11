"""Home-work summary tool for the study device.

The learning backend exposes GET /api/home/summary, which returns the pending
counts for all three subjects in one call:

    {"date": "2026-12-08",
     "tasks": {"chinese": {"due": 34, "deferred": 9, "reviewedToday": 15},
               "english": {"due": 26, "deferred": 1, "reviewedToday": 26},
               "math":    {"due": 19, "total": 22, "mastered": 14}}}

The plugin turns that into one spoken sentence and answers with Action.RESPONSE,
so the numbers are spoken verbatim instead of being paraphrased by the LLM.

Invocation contract (core/providers/tools/server_plugins/plugin_executor.py):
ToolType.WAIT calls the function **without** the connection object, and runs
synchronous functions in a worker thread. That is why this function has no
`conn` parameter and reads its settings from the environment instead of the
async config loader.

Environment (optional):
    HOMEWORK_API_BASE     default http://10.43.215.87 (k3s ClusterIP);
                          the WSL Docker deployment sets http://192.168.1.66:3000
    HOMEWORK_API_TIMEOUT  default 3 (seconds)
"""

import json
import os
import urllib.request

from config.logger import setup_logging
from plugins_func.register import Action, ActionResponse, ToolType, register_function

TAG = __name__
logger = setup_logging()

# ClusterIP of the learning backend's frontend service (nginx -> api).
DEFAULT_BASE_URL = "http://10.43.215.87"

GET_HOMEWORK_FUNCTION_DESC = {
    "type": "function",
    "function": {
        "name": "get_homework",
        "description": (
            "查询今天的学习任务：语文（字词听写）、英语（单词听写）、数学（错题练习）。"
            "当用户问“今天有什么作业”“今天还有哪些任务要完成”“今天还要学什么”"
            "“还有多少要复习”“作业做完没有”时调用。"
            "返回一句话汇报，包含每科待复习数量和今天已完成数量；"
            "如果所有科目都没有待办，会回答今天没有要做。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "subject": {
                    "type": "string",
                    "enum": ["chinese", "english", "math"],
                    "description": "只问某一科时传该学科；不问学科就不要传。",
                }
            },
            "required": [],
        },
    },
}

SUBJECT_LABELS = {"chinese": "语文", "english": "英语", "math": "数学"}
SUBJECT_UNITS = {"chinese": "个字词", "english": "个单词", "math": "道错题"}


def fetch_summary(base_url: str, timeout: float = 3.0) -> dict:
    url = base_url.rstrip("/") + "/api/home/summary"
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def compose_sentence(tasks: dict, only: str = None) -> str:
    parts = []
    any_due = False
    for key in ("chinese", "english", "math"):
        if only and key != only:
            continue
        task = tasks.get(key) or {}
        due = int(task.get("due") or 0)
        reviewed = int(task.get("reviewedToday") or 0)
        label = SUBJECT_LABELS[key]
        unit = SUBJECT_UNITS[key]
        if due <= 0:
            if reviewed > 0:
                parts.append(f"{label}已经完成{reviewed}{unit}")
            continue
        any_due = True
        if reviewed > 0:
            parts.append(f"{label}还有{due}{unit}要复习，今天已经完成{reviewed}{unit}")
        else:
            parts.append(f"{label}还有{due}{unit}要复习")

    if not any_due:
        if only:
            return f"{SUBJECT_LABELS[only]}今天没有要做的任务了。"
        # 服务端三科都显示完成：明确回答今天没有学习任务。
        return "今天没有要做的学习任务了，都完成啦，休息一下吧。"
    if only:
        return f"{SUBJECT_LABELS[only]}：" + "；".join(parts) + "。"
    return "今天的作业：" + "；".join(parts) + "。"


def _speak(text: str) -> ActionResponse:
    return ActionResponse(Action.RESPONSE, text, text)


@register_function("get_homework", GET_HOMEWORK_FUNCTION_DESC, ToolType.WAIT)
def get_homework(subject: str = None, *args, **kwargs):
    # `args`/`kwargs` swallow any extra arguments the runtime decides to pass;
    # never let a signature mismatch turn into spoken English text.
    if not isinstance(subject, str) or subject not in SUBJECT_LABELS:
        subject = None

    base_url = os.environ.get("HOMEWORK_API_BASE", DEFAULT_BASE_URL)
    try:
        timeout = float(os.environ.get("HOMEWORK_API_TIMEOUT", "3"))
    except ValueError:
        timeout = 3.0

    try:
        data = fetch_summary(base_url, timeout)
    except Exception as error:  # noqa: BLE001 - every failure stays speakable
        logger.bind(tag=TAG).warning(f"homework summary failed: {error}")
        return _speak("现在连不上学习服务，稍后再问我一次。")

    try:
        text = compose_sentence(data.get("tasks") or {}, subject)
    except Exception as error:  # noqa: BLE001 - malformed payload
        logger.bind(tag=TAG).warning(f"homework payload unexpected: {error}")
        return _speak("作业数据读不出来，让家长看一下后台。")

    logger.bind(tag=TAG).info(f"homework: {text}")
    return _speak(text)
