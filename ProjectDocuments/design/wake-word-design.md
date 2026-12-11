# 唤醒词设计方案：从「你好小智」换成「你好小布」

> 状态（2026-12-11）：**方案已整理，实施路线待选定**。当前固件仍使用 WakeNet
> `wn9_nihaoxiaozhi_tts`（「你好小智」），助手人设叫「小布」。
> 本文把「改唤醒词」这件事的设计、取舍、落地步骤和验收标准固定下来。
> 相关背景：`docs/study-device-stability_zh.md`（MultiNet 崩溃排查）、
> `design/modules/device-firmware.md`（音频引擎）。

## 1. 需求

用户希望把设备唤醒词从「你好小智」改为「你好小布」，同时回答两个问题：

1. 怎么改？
2. 会不会多占内存和 CPU？

## 2. 为什么不能“改个字符串”

唤醒词是 ESP-SR 模型里的声学参数，不是文本配置。

- 固件里能改的只有：选哪个模型（`CONFIG_SR_WN_*`）、MultiNet 的拼音命令词
  （`CONFIG_CUSTOM_WAKE_WORD`）、以及上报给服务端的显示文本。
- ESP-SR 2.4.7 自带 75 个 WakeNet 模型目录，`scripts/build.py --list-wake-words`
  可列出 64 个可选模型；其余是旧版本模型（`wn7_*` / `wn8_*`）、占位目录和未开放
  Kconfig 的模型。**没有「小布」或 `xiaobu`**；最接近的是
  「小滨小滨/小冰小冰」「你好小鑫」「你好小安」。
- `model/wakenet_model/wn9_customword` 名字像“自定义词模型”，但它的
  `wn9_data` 与 `wn9_xiaoaitongxue`（小爱同学）的 sha256 **完全相同**
  （`437d0211…f11`），只是占位副本，不能换任意词。
- 仓库里现成的自定义路径是 `--wake-word custom`，它走的是 **MultiNet**
  （`main/audio/engines/afe_audio_engine.cc` 中 `WakeDetector::kMultiNet`
  → `CustomWakeWord`），不是 WakeNet。

## 3. 方案对比

| 方案 | Flash | 内部 RAM | CPU | 唤醒效果 | 周期/成本 |
|---|---|---|---|---|---|
| **A. MultiNet 自定义**（仓库已支持） | assets +2.6 MB（`mn7_cn`） | **+45 KB；`minimal sram` 58,880 → 7,784 B** | 明显更高（每帧声学 + 解码搜索） | 一般：慢、易误唤醒 | 一条命令，约 10 分钟 |
| **B. microWakeWord 自训** | 模型几十 KB + TFLite Micro 数百 KB | 与 WakeNet 同量级或更低 | 低 | 待实测（中文） | 3–5 天开发 |
| **C. 乐鑫 WakeNet 定制** | 与现成词相同（约 296 KB） | **零额外开销** | 与现成词相同 | 最好 | 商务询价 + 等待 |
| **D. WakeNet TTS 自训**（esp-sr #88 路线） | 同 WakeNet | 同 WakeNet | 同 WakeNet | 不保证 | 需要训练环境/数据，研究性 |
| **E. 现成词 + 人设叫小布**（当前状态） | 0 | 0 | 0 | 最好 | 0，但唤醒词不是“小布” |

内存数字来源：`docs/study-device-stability_zh.md` 对同一块 `study-tft-18`
的实测（MultiNet 时 `minimal sram` 7,784 B，WakeNet 时 58,880 B）。

## 4. 推荐路线（待确认）

以下是建议的取舍，尚未最终选定；选定后更新本节与 §10。

按优先级：

1. **首选 C（乐鑫官方定制 WakeNet）**。这是唯一“零额外 RAM/CPU、效果最好”的
   路线。需要商务询价与等待，报价与周期以乐鑫为准，本方案不预设价格。
2. **免费路线选 B（microWakeWord 自训）**。先做 spike：训一个「你好小布」模型，
   用真机录音离线验收唤醒率/误唤醒；通过再移植进固件，不通过则维持 E。
3. **A（MultiNet）只作为临时验证**，不作为发布固件。这块板子已经因为 MultiNet
   触发过 `Cache error` 重启。
4. **E 是兜底**：继续用「你好小智」唤醒，助手仍自称「小布」；这是当前状态。

> 不做 D 作为主路线：自训 WakeNet 需要训练环境和数据，产出与库版本兼容性
> 无法保证，投入产出比低于 C/B。

## 5. 方案 A 的落地步骤（临时验证用）

```sh
python scripts/build.py study-ai/study-s3-tft18 --name study-tft-18 \
  --language zh-CN --wake-word custom \
  --custom-wake-word "ni hao xiao bu" --custom-wake-word-display "你好小布"
```

- 拼音必须**小写、空格分隔**；`scripts/build.py` 的 `_wake_word_sdkconfig_options`
  会校验（`[a-z ]+`），并写入：
  - `CONFIG_USE_CUSTOM_WAKE_WORD=y`
  - `CONFIG_SR_MN_CN_MULTINET7_QUANT=y`
  - `CONFIG_CUSTOM_WAKE_WORD="ni hao xiao bu"`
  - `CONFIG_CUSTOM_WAKE_WORD_DISPLAY="你好小布"`
  - `CONFIG_CUSTOM_WAKE_WORD_THRESHOLD=20`
- **必须连 assets 分区一起烧**（模型在 assets，`partitions/v2/16m.csv` 里偏移
  `0x800000`）。只烧 app 会“应用是新的、模型是旧的”，AFE 静默退回其他引擎——
  这正是上次误判“堆调优无效”的原因。烧 `merged` 镜像最省事。
- 可尝试 `multinet_->switch_loader_mode(data, ESP_MN_LOAD_FROM_FLASH)`
  （mn7 支持，ESP-SR 头文件里有 `esp_mn_iface_op_switch_loader_mode_t`），
  把更多权重放 Flash，换 `config.h` 的堆参数：
  `CONFIG_SPIRAM_MALLOC_ALWAYSINTERNAL=8192` /
  `CONFIG_SPIRAM_MALLOC_RESERVE_INTERNAL=131072`，实测 `After AFE create` 那行。
  注意：堆调优此前**从未被真正验证**（旧结论已更正）。
- 服务端 `wakeup_words` 必须同步改成「你好小布」，否则上报的唤醒文本不会被
  识别为唤醒词（服务端按 `filtered_text in conn.config["wakeup_words"]` 判断）。

## 6. 方案 B 的落地步骤（microWakeWord）

1. 用 ESPHome microWakeWord 的训练 notebook 训「你好小布」：Piper 中文 TTS 生成
   样本 + 加噪增广；先在 PC 上用真机录音做离线验证（唤醒率/误唤醒率）。
2. 移植推理：`esp-tflite-micro` + 流式 40 ms 特征前端，做成 IDF 组件（主要工作量）。
3. 接进固件：新建 `main/audio/wake_words/micro_wake_word.{h,cc}` 实现 `WakeWord`
   接口，模仿 `CustomWakeWord` 的接法——`AfeAudioEngine::HandleWakeWordResult()`
   已把 AFE 输出喂给外部检测器，加一个 `WakeDetector::kMicroWakeWord` 分支。
4. 配置链：`main/Kconfig.projbuild` 的 `WAKE_WORD_TYPE` 加选项 →
   `scripts/build.py` 加别名/模型名 → `main/CMakeLists.txt` /
   `scripts/build_default_assets.py` 打包模型。
5. `GetWakeWords()` 返回「你好小布」，启动提示才会显示正确。

## 7. 方案 C 的落地步骤（定制 WakeNet）

1. 向乐鑫提交唤醒词定制需求，拿到模型目录（结构与现成 `wn9_*` 相同）。
2. 把模型放进 ESP-SR 的 model 目录。注意 `managed_components/` 是 vendor 目录，
   `AGENTS.md` 禁止手改；要么做成项目内组件，要么在构建时打补丁。
3. 在 ESP-SR 的 `Kconfig.projbuild` 里加 `config SR_WN_WN9_XXX`，才能用
   `--wake-word wn9_xxx`。
4. 固件代码无需改：`AfeAudioEngine` 走 `CONFIG_SR_WN_*` 选模型。
5. 同步改服务端 `wakeup_words`（见 §5）。

## 8. 验收标准

无论走哪条路线，都要在同一块 `study-tft-18` 上验证：

| 项 | 标准 |
|---|---|
| 启动日志 | `Model 0:` 是预期模型；`After AFE create: free=… min=… largest=…` 内部 RAM 留足余量 |
| 唤醒 | 正常语速、1 m 内连续 10 次唤醒 ≥ 9 次 |
| 误唤醒 | 1 小时家庭背景音（电视/说话）误唤醒 ≤ 1 次 |
| 稳定性 | 连续对话 30 分钟 + 完整一轮听写，无 `Cache error`、无看门狗重启 |
| 服务端 | `listen/detect` 上报的文本与 `wakeup_words` 一致；关闭唤醒开场白后无多余语音 |
| 内存 | `minimal sram` 不低于 30 KB（WakeNet 参考值约 58.8 KB） |
| CPU | 需要时开 `CONFIG_FREERTOS_GENERATE_RUN_TIME_STATS`，比较多轮对话占用 |

CPU 无法只靠推理给出确切百分比；仓库里只测过 RAM。要下结论必须实测
`vTaskGetRunTimeStats` 的对比数据。

## 9. 风险与注意事项

| 风险 | 说明 | 缓解 |
|---|---|---|
| 只烧 app 不烧 assets | 模型与固件不匹配，AFE 静默退回 | 烧 merged；启动日志核对 `Model 0` |
| ota 槽位 | 设备按 otadata 启动，切槽后可能仍跑旧镜像 | 必要时两个 ota 槽都写；擦 NVS 或配网页重置 |
| MultiNet 内存 | +45 KB 内部 RAM，Wi-Fi 收包缓冲回退 PSRAM 会崩 | 先实测 `min sram`；不达标不发布 |
| 服务端唤醒词表 | 设备上报文本不在 `wakeup_words` 里，会被当成普通对话交给 LLM | 改固件同时改服务端配置 |
| 显示文本 | `--custom-wake-word-display` 只影响上报/提示，不是声学模型 | 别把显示文本当成“换词成功” |
| WakeNet 定制周期 | 商务流程不可控 | 先用 E/B 兜底，不阻塞发布 |

## 10. 当前状态与下一步

- 当前固件（`0.1.0.202612101515`）与本地服务端均为「你好小智」，
  服务端 `.config.yaml` 的 `wakeup_words: ["你好小智"]`。
- 待决定第一步：
  - 走 A：10 分钟出验证固件，先确认“能唤醒”和 `min sram` 底数；
  - 走 B：搭训练 + 离线验证环境，3–5 天后决定是否移植；
  - 走 C：发起定制询价，同时维持 E。
- 本文档随路线推进更新“决策”和“当前状态”两节，保留其余路线作为备选记录。
