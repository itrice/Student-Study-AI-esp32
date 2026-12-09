import time
import json
import re
import asyncio
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.connection import ConnectionHandler
from core.utils.util import audio_to_data
from core.handle.abortHandle import handleAbortMessage
from core.handle.intentHandler import handle_user_intent
from core.utils.output_counter import check_device_output_limit
from core.handle.sendAudioHandle import send_stt_message, SentenceType

TAG = __name__

# ---------------------------------------------------------------------------
# 学习模式闸门（本地补丁）
#
# 听写期间不能让大模型参与：它会寒暄、会编词表，更会去调用 play_music、change_role
# 这类服务端工具。这里在“识别文本 -> 大模型”之间直接拦一道：
#   * 开始听写的说法 -> 置位 study_mode，调用设备端听写工具，然后 return
#   * study_mode 内的白名单命令 -> 调用对应设备工具，然后 return
#   * study_mode 内的其他任何话 -> 直接忽略（不进 LLM、不出声、无副作用）
#   * 不在 study_mode -> 返回 False，走原本流程
#
# 升级 xiaozhi-server 镜像后需要重新生成本文件（对照上游的同名文件）。
# ---------------------------------------------------------------------------

STUDY_START_WORDS = (
    "开始语文听写",
    "语文听写",
    "开始英语听写",
    "英语听写",
    "开始听写",
)

STUDY_COMMANDS = (
    (("听写完成", "听写结束", "结束听写", "写完了"), "self.dictation.stop", True),
    (("再播放一遍", "再读一遍", "重复一遍", "再放一遍"), "self.dictation.repeat", False),
    (("下一个", "下一条", "下一个词", "下一题"), "self.dictation.next", False),
    (("上一个", "上一条", "上一个词"), "self.dictation.prev", False),
)

_PUNCT_RE = re.compile(r"[\s。，、！？,.!?\"'“”‘’：:；;]")


def _normalize_command(text: str) -> str:
    return _PUNCT_RE.sub("", text or "")


async def _call_device_tool(conn, name: str, args: dict):
    """直接调用设备端 MCP 工具，不经过大模型。

    设备上报的工具名是 "self.dictation.start"，而 MCPClient 内部按净化名
    （非字母数字转下划线）存放，所以这里必须转换后再调用，否则会报“工具不存在”。
    """
    client = getattr(conn, "mcp_client", None)
    if not client:
        conn.logger.bind(tag=TAG).warning(f"学习模式：设备 MCP 客户端不可用，跳过 {name}")
        return
    try:
        from core.providers.tools.device_mcp.mcp_handler import call_mcp_tool
        from core.utils.util import sanitize_tool_name

        sanitized = sanitize_tool_name(name)
        if not client.has_tool(sanitized):
            conn.logger.bind(tag=TAG).warning(
                f"学习模式：设备未提供工具 {name}（净化名 {sanitized}）"
            )
            return
        await call_mcp_tool(conn, client, sanitized, json.dumps(args, ensure_ascii=False))
    except Exception as exc:  # noqa: BLE001 - 学习模式不能因为一次调用失败就中断
        conn.logger.bind(tag=TAG).warning(f"学习模式：调用 {name} 失败: {exc}")


async def handle_study_command(conn, text: str) -> bool:
    """True 表示这句话已被学习模式消费，不能再进入大模型。"""
    normalized = _normalize_command(text)
    if not normalized:
        return False

    for word in STUDY_START_WORDS:
        if word in normalized:
            subject = "english" if "英语" in normalized else "chinese"
            conn.study_mode = True
            await send_stt_message(conn, text)
            await _call_device_tool(
                conn, "self.dictation.start", {"subject": subject, "scope": "new"}
            )
            conn.logger.bind(tag=TAG).info(f"学习模式：开始 {subject} 听写")
            return True

    if not getattr(conn, "study_mode", False):
        return False

    for words, tool_name, ends_session in STUDY_COMMANDS:
        if any(word in normalized for word in words):
            await send_stt_message(conn, text)
            await _call_device_tool(conn, tool_name, {})
            if ends_session:
                conn.study_mode = False
            conn.logger.bind(tag=TAG).info(f"学习模式：执行 {tool_name}")
            return True

    # 学习模式里任何非命令的输入都被吞掉：不进 LLM，就不会答话、不会调工具。
    conn.logger.bind(tag=TAG).info(f"学习模式：忽略非命令输入「{text}」")
    return True



async def handleAudioMessage(conn: "ConnectionHandler", pcm_frame):
    # 当前片段是否有人说话
    have_voice = conn.vad.is_vad(conn, pcm_frame)
    # 如果设备刚刚被唤醒，短暂忽略VAD检测
    if hasattr(conn, "just_woken_up") and conn.just_woken_up:
        have_voice = False
        # 设置一个短暂延迟后恢复VAD检测
        if not hasattr(conn, "vad_resume_task") or conn.vad_resume_task.done():
            conn.vad_resume_task = asyncio.create_task(resume_vad_detection(conn))
        return
    # 服务端AEC功能需要实时触发打断
    if conn.client_aec and have_voice:
        if conn.client_is_speaking and conn.client_listen_mode != "manual":
            await handleAbortMessage(conn)
    # 设备长时间空闲检测，用于say goodbye
    await no_voice_close_connect(conn, have_voice)
    # 接收音频
    await conn.asr.receive_audio(conn, pcm_frame, have_voice)


async def resume_vad_detection(conn: "ConnectionHandler"):
    # 等待2秒后恢复VAD检测
    await asyncio.sleep(2)
    conn.just_woken_up = False


async def startToChat(conn: "ConnectionHandler", text):
    # 检查输入是否是JSON格式（包含说话人信息）
    speaker_name = None
    actual_text = text

    try:
        # 尝试解析JSON格式的输入
        if text.strip().startswith("{") and text.strip().endswith("}"):
            data = json.loads(text)
            if "speaker" in data and "content" in data:
                speaker_name = data["speaker"]
                actual_content = data["content"]
                conn.logger.bind(tag=TAG).info(f"解析到说话人信息: {speaker_name}")

                # 仅在该说话人首次出现时保留 {"speaker":...} JSON，让模型自然称呼一次；
                # 后续轮降为纯文本，避免每轮重复出现名字诱导模型反复称呼
                if speaker_name not in conn.introduced_speakers:
                    conn.introduced_speakers.add(speaker_name)
                    actual_text = text
                else:
                    actual_text = actual_content
            elif "content" in data:
                # FunASR 等返回 {"content","language","emotion"}：只把识别正文交给 LLM，
                # 否则整段 JSON 会进入对话历史
                actual_text = data["content"]
    except (json.JSONDecodeError, KeyError):
        # 如果解析失败，继续使用原始文本
        pass

    # 保存说话人信息到连接对象
    if speaker_name:
        conn.current_speaker = speaker_name
    else:
        conn.current_speaker = None

    if conn.need_bind:
        await check_bind_device(conn)
        return

    # 如果当日的输出字数大于限定的字数
    if conn.max_output_size > 0:
        if check_device_output_limit(
            conn.headers.get("device-id"), conn.max_output_size
        ):
            await max_out_size(conn)
            return

    # manual 模式下不打断正在播放的内容
    if conn.client_is_speaking and conn.client_listen_mode != "manual":
        await handleAbortMessage(conn)

    # 学习模式闸门：命中命令直接驱动设备，其余输入在学习模式下被忽略
    from core.handle.study_mode import handle_study_command as _study_gate

    if await _study_gate(conn, actual_text):
        return

    # 首先进行意图分析，使用实际文本内容
    intent_handled = await handle_user_intent(conn, actual_text)

    if intent_handled:
        # 如果意图已被处理，不再进行聊天
        return

    # 意图未被处理，继续常规聊天流程，使用实际文本内容
    await send_stt_message(conn, actual_text)

    # 准备开始新会话
    conn.client_abort = False

    conn.executor.submit(conn.chat, actual_text)


async def no_voice_close_connect(conn: "ConnectionHandler", have_voice):
    if have_voice:
        conn.last_activity_time = time.time() * 1000
        return
    # 只有在已经初始化过时间戳的情况下才进行超时检查
    if conn.last_activity_time > 0.0:
        no_voice_time = time.time() * 1000 - conn.last_activity_time
        close_connection_no_voice_time = int(
            conn.config.get("close_connection_no_voice_time", 120)
        )
        if (
            not conn.close_after_chat
            and no_voice_time > 1000 * close_connection_no_voice_time
        ):
            conn.close_after_chat = True
            conn.client_abort = False
            end_prompt = conn.config.get("end_prompt", {})
            if end_prompt and end_prompt.get("enable", True) is False:
                conn.logger.bind(tag=TAG).info("结束对话，无需发送结束提示语")
                await conn.close()
                return
            prompt = end_prompt.get("prompt")
            if not prompt:
                prompt = "请你以```时间过得真快```未来头，用富有感情、依依不舍的话来结束这场对话吧。！"
            await startToChat(conn, prompt)


async def max_out_size(conn: "ConnectionHandler"):
    # 播放超出最大输出字数的提示
    conn.client_abort = False
    text = "不好意思，我现在有点事情要忙，明天这个时候我们再聊，约好了哦！明天不见不散，拜拜！"
    await send_stt_message(conn, text)
    file_path = "config/assets/max_output_size.wav"
    opus_packets = await audio_to_data(file_path)
    conn.tts.tts_audio_queue.put((SentenceType.LAST, opus_packets, text))
    conn.close_after_chat = True


async def check_bind_device(conn: "ConnectionHandler"):
    if conn.bind_code:
        # 确保bind_code是6位数字
        if len(conn.bind_code) != 6:
            conn.logger.bind(tag=TAG).error(f"无效的绑定码格式: {conn.bind_code}")
            text = "绑定码格式错误，请检查配置。"
            await send_stt_message(conn, text)
            return

        text = f"请登录控制面板，输入{conn.bind_code}，绑定设备。"
        await send_stt_message(conn, text)

        # 播放提示音
        music_path = "config/assets/bind_code.wav"
        opus_packets = await audio_to_data(music_path)
        conn.tts.tts_audio_queue.put((SentenceType.FIRST, opus_packets, text))

        # 逐个播放数字
        for i in range(6):  # 确保只播放6位数字
            try:
                digit = conn.bind_code[i]
                num_path = f"config/assets/bind_code/{digit}.wav"
                num_packets = await audio_to_data(num_path)
                conn.tts.tts_audio_queue.put((SentenceType.MIDDLE, num_packets, None))
            except Exception as e:
                conn.logger.bind(tag=TAG).error(f"播放数字音频失败: {e}")
                continue
        conn.tts.tts_audio_queue.put((SentenceType.LAST, [], None))
    else:
        # 播放未绑定提示
        conn.client_abort = False
        text = f"没有找到该设备的版本信息，请正确配置 OTA地址，然后重新编译固件。"
        await send_stt_message(conn, text)
        music_path = "config/assets/bind_not_found.wav"
        opus_packets = await audio_to_data(music_path)
        conn.tts.tts_audio_queue.put((SentenceType.LAST, opus_packets, text))
