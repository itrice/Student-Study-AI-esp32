"""用 WebSocket 假设备验证服务端学习模式闸门（无需真机）。

流程：
  1. 连 ws://<host>:<port>/xiaozhi/v1/，发 hello；
  2. 不发音频，直接发 {"type":"listen","state":"detect","text":...} 模拟 ASR 结果；
  3. 统计服务端回来的 stt/tts 文本与 Opus 音频帧。

用法（IDF 的 python 环境自带 websockets）：
    source /home/itrice/projects/SSAA/toolchain/esp-idf/export.sh
    python deploy/local/xiaozhi-server/tools/fake_device_test.py \
        ws://192.168.1.111:8000/xiaozhi/v1/
"""

import asyncio
import json
import sys
import uuid

import websockets


class FakeDevice:
    def __init__(self, url):
        self.url = url
        self.audio_frames = 0
        self.audio_bytes = 0
        self.stt = []
        self.tts_states = []
        self.sentences = []
        self.mcp_calls = []

    async def run(self, script):
        headers = {
            "Device-Id": "02:00:00:00:00:99",
            "Client-Id": uuid.uuid4().hex,
            "Authorization": "Bearer test",
        }
        try:
            async with websockets.connect(self.url, additional_headers=headers) as ws:
                await self._hello(ws)
                reader = asyncio.create_task(self._reader(ws))
                await asyncio.sleep(1.0)
                for step in script:
                    text, wait = step if isinstance(step, tuple) else (step, 6.0)
                    print(f">>> {text!r}")
                    await ws.send(
                        json.dumps({"type": "listen", "state": "detect", "text": text})
                    )
                    await asyncio.sleep(wait)
                reader.cancel()
        except Exception as exc:  # noqa: BLE001
            print("connection error:", type(exc).__name__, exc)

    async def _hello(self, ws):
        await ws.send(
            json.dumps(
                {
                    "type": "hello",
                    "version": 1,
                    "transport": "websocket",
                    "audio_params": {
                        "format": "opus",
                        "sample_rate": 24000,
                        "channels": 1,
                        "frame_duration": 60,
                    },
                    "features": {"mcp": True},
                }
            )
        )

    async def _reader(self, ws):
        try:
            async for message in ws:
                if isinstance(message, bytes):
                    self.audio_frames += 1
                    self.audio_bytes += len(message)
                    continue
                data = json.loads(message)
                kind = data.get("type")
                if kind == "stt":
                    self.stt.append(data.get("text", ""))
                    print("<<< stt:", data.get("text"))
                elif kind == "tts":
                    state = data.get("state")
                    self.tts_states.append(state)
                    if state == "sentence_start":
                        self.sentences.append(data.get("text", ""))
                        print("<<< tts sentence:", data.get("text"))
                    elif state == "start":
                        print("<<< tts start")
                    elif state == "stop":
                        print("<<< tts stop")
                elif kind == "mcp":
                    payload = data.get("payload", {})
                    if payload.get("method") in ("tools/call", "initialize", "tools/list"):
                        print("<<< mcp", payload.get("method"), payload.get("id"))
                    if payload.get("method") == "tools/call":
                        self.mcp_calls.append(payload.get("params", {}).get("name"))
                        tool_id = payload.get("id")
                        await ws.send(
                            json.dumps(
                                {
                                    "type": "mcp",
                                    "payload": {
                                        "jsonrpc": "2.0",
                                        "id": tool_id,
                                        "result": {
                                            "content": [{"type": "text", "text": "ok"}]
                                        },
                                    },
                                }
                            )
                        )
                        print(">>> mcp result", tool_id)
                    elif payload.get("method") == "tools/list":
                        await ws.send(
                            json.dumps(
                                {
                                    "type": "mcp",
                                    "payload": {
                                        "jsonrpc": "2.0",
                                        "id": payload.get("id"),
                                        "result": {
                                            "tools": [
                                                {"name": n, "description": n, "inputSchema": {"type": "object", "properties": {}}}
                                                for n in (
                                                    "self.study.show_page",
                                                    "self.study.status_text",
                                                    "self.study.set_mode",
                                                )
                                            ]
                                        },
                                    },
                                }
                            )
                        )
                    elif payload.get("method") == "initialize":
                        await ws.send(
                            json.dumps(
                                {
                                    "type": "mcp",
                                    "payload": {
                                        "jsonrpc": "2.0",
                                        "id": payload.get("id"),
                                        "result": {
                                            "protocolVersion": "2024-11-05",
                                            "capabilities": {},
                                            "serverInfo": {"name": "fake", "version": "1"},
                                        },
                                    },
                                }
                            )
                        )
                elif kind == "hello":
                    print("<<< hello:", data.get("transport"))
        except asyncio.CancelledError:
            pass


async def main():
    url = sys.argv[1] if len(sys.argv) > 1 else "ws://192.168.1.111:8000/xiaozhi/v1/"
    script = [
        "开始英语听写",
        ("下一个", 6.0),
        ("再读一遍", 6.0),
        ("今天天气怎么样", 4.0),
        ("听写结束", 4.0),
    ]
    device = FakeDevice(url)
    await device.run(script)
    print()
    print("stt:", device.stt)
    print("sentences:", device.sentences[:6])
    print("tts states:", device.tts_states[:8])
    print("mcp calls:", device.mcp_calls)
    print("audio frames:", device.audio_frames, "bytes:", device.audio_bytes)


if __name__ == "__main__":
    asyncio.run(main())
