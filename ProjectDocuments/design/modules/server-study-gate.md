# 模块设计：服务端学习模式闸门

> 对应代码：`deploy/local/xiaozhi-server/study_mode.py` 与
> `receiveAudioHandle.py`；k3s 等价文件在 `deploy/k3s/xiaozhi-server/patches/`。
> 两份逻辑相同，差异只在环境变量默认值（见 §7）。

## 1. 要解决的问题

学习期间不能让大模型参与：

- 模型会寒暄、会编词表、会把工具名念出来（曾出现 `self_study_stop{}`）；
- 任何话语都会触发一轮 ASR → LLM → TTS，输出不可控、也白花钱；
- 孩子说“今天天气怎么样”，设备不该回答。

因此闸门卡在 **ASR 文本 → 大模型** 之间：命中学习命令由闸门自己执行，
未命中的学习期间输入直接丢弃/限流提醒，**模型完全不运行**。

## 2. 接入点

`receiveAudioHandle.py` 是上游同名文件的补丁版。它在 `startToChat()` 里插入：

```python
from core.handle.study_mode import handle_study_command as _study_gate
if await _study_gate(conn, actual_text):
    return
```

- 返回 `True` 表示这句话已被学习模式消费，不再进入意图识别/聊天。
- 上游的 `handle_user_intent` / `conn.chat` 在不同镜像签名不同（旧镜像没有
  `speaker` 参数）。补丁用 `inspect.signature` 判断后再传，避免 `TypeError`
  导致整条 WebSocket 被关闭（设备表现为“显示聆听中，说话没反应”）。
- 设备按键上报的合成文本也走这里（`{"type":"listen","state":"detect","text":"下一个"}`），
  因此按键和语音受同一套规则约束。

## 3. 状态机

每个连接对象上有：

| 字段 | 含义 |
|---|---|
| `study_state` | `chat | menu | dictation | math` |
| `study_subject` | `chinese / english / math` |
| `study_items` | 当前队列（听写词或数学题） |
| `study_index` | 当前下标 |
| `study_showing_answer` | 数学是否在看答案 |
| `study_token` | 会话代号，切词/结束时自增，用于取消旧播放任务 |
| `study_last_active` | 最近一次命令时间，供看门狗 |
| `study_last_remind` | 最近一次“请专心”提醒时间，限流用 |
| `study_task` / `study_watchdog` | 播放任务与看门狗任务 |

```
chat ──「开始学习/进入学习模式/我要学习/开始上课」──▶ menu（30 秒无响应自动回 chat）
chat ──「开始语文听写 / 开始英语听写 / 开始数学作业」──▶ dictation / math
menu ──「语文/英语/数学」──▶ dictation / math
menu ──「结束学习」──▶ chat（菜单可退出，不困住孩子）
dictation / math ──「听写结束/写完了/完成作业」或「结束学习」──▶ chat
dictation / math ── 180 秒无命令（看门狗）──▶ chat
```

进入学习模式时调用设备 `self.study.set_mode {active:true}`；退出时
`set_mode {active:false}` 并清空状态条。

## 4. 命令白名单

匹配前先归一化：去标点/空白、全角转半角、转小写；再用**子串包含匹配**
（“好的下一个”也算命中）。每类命令配 2–3 种说法。

| 状态 | 命令 | 动作 |
|---|---|---|
| menu | 语文/中文/生字/字词；英语/英文/english/单词；数学/算术/错题/做题 | 直接进入对应科目 |
| menu | 结束学习/退出学习/不学了 | 回 chat |
| menu | 其他 | 重复提示“现在只支持语文听写、英语听写和数学作业，你想做哪一个？” |
| dictation | 下一个 / 下一条 / 下一个词 | 下一词；已是最后一个则结束 |
| dictation | 上一个 / 上一条 | 上一词（下限 0） |
| dictation | 再播放一遍 / 再读一遍 / 再说一遍 / 重复 | 重播当前词 |
| dictation | 听写完成 / 听写结束 / 写完了 / 完成听写 / 不听了 | 结束，播“听写结束，真棒” |
| dictation | 退出学习 / 结束学习 / 退出 | 结束，播“已退出学习” |
| dictation | 其他 | 15 秒限流提醒“现在是学习时间，请专心听写”，**不进 LLM** |
| math | 下一题 / 下一张 / 下一道 | 下一题；最后一题则结束 |
| math | 上一题 / 上一张 | 上一题 |
| math | 看答案 / 显示答案 / 答案 | 推 answerUrl，状态 `A` |
| math | 看题目 / 回到题目 / 题目 | 推 questionUrl，状态 `Q` |
| math | 完成作业 / 作业完成 / 做完了 / 结束作业 | 结束，播“数学作业完成，辛苦了” |
| math | 其他 | 15 秒限流提醒“现在是学习时间，请专心做作业” |

聊天状态下说「结束学习」也由闸门直接应答（“好的，休息一下吧”），
不交给模型——否则模型会把它当工具名念出来。

## 5. 听写播放时序（关键）

```
_download_word(subject, id)
  └─ GET {STUDY_API_BASE}/api/eink/audio?subject=&id=    → 临时 .ogg
_duration_seconds(path)  → pydub 估算时长，失败按 1.2 秒

_begin_speech(conn):
  新 sentence_id；client_abort=False；client_is_speaking=True
  tts_audio_first_sentence=True
  await send_tts_message(conn, "start")     ← 设备进入 speaking 的前提

FIRST(ACTION)  → 重置句子
MIDDLE(FILE) × REPEAT_TIMES，每遍之间 sleep(duration + GAP_SECONDS)
LAST(ACTION)   → sendAudioMessage 会发 tts/stop，设备回到聆听
```

必须遵守的顺序与原因：

1. **先 `tts/start` 再投音频**。设备只在 `speaking` 状态接收音频；不发 start，
   服务端推来的音频会被固件丢弃，屏幕停在“聆听中”。
2. **文本/文件必须走 MIDDLE**。`SentenceType.FIRST` 只重置状态；FIRST 携带的
   TEXT/FILE 会被 `tts_text_priority_thread` 的 FIRST 分支吞掉。
3. **设备工具调用必须 fire-and-forget**（`_fire_device_tool` →
   `asyncio.create_task`，保留任务引用）。闸门跑在连接收包协程里；如果在这里
   `await call_mcp_tool`，设备返回的 MCP 结果排在同一死锁链后面，永远处理不到，
   只能等 30 秒超时。
4. 设备工具名要 sanitize（`self.study.show_page` 在 MCPClient 内是
   `self_study_show_page`），调用前用 `sanitize_tool_name` 并检查
   `client.has_tool()`。

## 6. 数学模式

- 队列来自 `GET /api/eink/bundle`，取 `playlist[].subject == "math"` 的 items。
- 每题通过 `self.study.show_page {url}` 推整页（questionUrl / answerUrl），
  同时 `self.study.status_text {text:"M 3/5 Q"}`。
- 设备端 `StudyController` 带 ETag：同 URL 第二次请求用 `If-None-Match`，
  304 时不重刷；不同 URL 绝不复用 ETag。

## 7. 参数与环境变量

| 变量 | 本地 Docker | k3s 补丁默认 | 作用 |
|---|---|---|---|
| `STUDY_API_BASE` | `http://192.168.1.66:3000` | `http://192.168.1.66:3000` | 学习后端 |
| `STUDY_REPEAT_TIMES` | `2`（compose 覆盖） | `2`（补丁默认，2026-12-12 起与本地一致） | 每词朗读遍数 |
| `STUDY_GAP_SECONDS` | `2` | `2` | 两遍之间的静音间隔 |
| `STUDY_IDLE_SECONDS` | `180` | `180` | 无命令自动结束 |
| `STUDY_MAX_ITEMS` | `25` | `25` | 每轮词数上限 |
| `STUDY_MCP_TIMEOUT` | `8` | `8` | 调用设备工具的超时 |
| `MENU_TIMEOUT_SECONDS` | `30`（常量） | `30` | 菜单等待科目 |

> 两份文件现已同步（内容一致）；部署时仍以环境变量为准，改文件后要
> 同步部署（本机重启容器 / k3s 更新 ConfigMap 并滚动重启）。

## 8. 部署与验证

本机 Docker：文件以 bind mount 覆盖进容器，改完
`docker restart xiaozhi-server-local`。

k3s：文件通过 `xiaozhi-study-guard` ConfigMap 挂进容器：

```powershell
kubectl create configmap xiaozhi-study-guard -n xiaozhi `
  --from-file=study_mode.py=deploy/k3s/xiaozhi-server/patches/study_mode.py `
  --from-file=receiveAudioHandle.py=deploy/k3s/xiaozhi-server/patches/receiveAudioHandle.py `
  --dry-run=client -o yaml | kubectl apply -f -
kubectl rollout restart deployment/xiaozhi-server -n xiaozhi
```

只烧固件不会让 k3s 上的闸门生效。

验证：

```bash
# 纯逻辑 + 真后端（假 conn）
python3 deploy/local/xiaozhi-server/tools/study_gate_sim.py

# 假设备走 WebSocket（验证 tts/start、音频帧、MCP 调用）
python deploy/local/xiaozhi-server/tools/fake_device_test.py ws://192.168.1.111:8000/xiaozhi/v1/
```

真机验收（日志关键字）：

- `学习模式：开始 english 听写，共 N 个词，每词 2 遍`
- `学习模式：第 x/N 个词，第 1/2 遍`
- 非命令：`学习模式：忽略非命令输入「…」`，且没有 `大模型收到用户消息`
- 结束：`学习模式：结束（原状态 dictation）`

## 9. 已知边界

- 不与大模型共享对话历史：学习期间的命令不会进入 LLM 上下文。
- 听写不判分、不回写 `POST /api/vocab/reviews`，词会停留在“到期”。
- 断网时 ASR 不可用 → 语音命令失效；看门狗会超时结束会话。
- 播放与命令并发时靠 `study_token` 取消旧任务；快速连续“下一个”以最后一次为准。
- 语言/方言说的是数字与单位（“25 个词”），由 TTS 读，不做逐字纠错。
