# ESP32 连接的服务清单

本文记录设备固件里**所有会发起网络连接的目标**，以及各自在哪里配置。换网络、
换服务器、排查"为什么连不上"时先看这里。

## 总览

```
                    ┌──────────────────────────────┐
   ① 语音链路 ─────▶│ xiaozhi-server               │
   OTA + WebSocket  │ 192.168.1.66:8003 / :8000    │
                    └──────────────────────────────┘
                                 ▲
                    ESP32-S3（study-tft-18）
                                 ▼
                    ┌──────────────────────────────┐
   ② 学习内容 ─────▶│ 学习后端 (student-study-ai-agent, dev) │
   队列/整页/听写/音频 │ 192.168.1.66:30082           │
                    └──────────────────────────────┘
```

## ① 语音链路：xiaozhi-server

| 用途 | 地址 | 配置位置 |
|---|---|---|
| OTA（启动时取服务端配置） | `http://192.168.1.66:8003/xiaozhi/ota/` | 编译期 `CONFIG_OTA_URL`（`--ota-url` 参数）；运行期 NVS `wifi.ota_url` 优先 |
| WebSocket（语音通道） | `ws://192.168.1.66:8000/xiaozhi/v1/` | **不是固件写死的**：由 OTA 响应下发，改服务端 `server.websocket` 即可 |

OTA 响应示例（实测）：

```json
{"server_time":{...},"firmware":{"version":"2.6.0","url":""},
 "websocket":{"url":"ws://192.168.1.66:8000/xiaozhi/v1/","token":""}}
```

## ② 学习内容：学习后端

| 用途 | 路径 | 说明 |
|---|---|---|
| 错题队列 | `/api/eink/queue?limit=20` | 数学错题 |
| 整页位图 | `/api/eink/page?id=&mode=question\|answer` | 800×480 1bpp，48000 字节 |
| 听写队列 | `/api/vocab/dictation?subject=chinese\|english&scope=new\|review` | 语文/英语共用 |
| 听写音频 | `/api/eink/audio?subject=&id=` | **OGG / Opus / 单声道 / 24 kHz**，设备只支持这个格式 |

基地址：`http://192.168.1.66:30082`

- 编译期默认值：`main/study/study_client.cc` 的 `kDefaultBaseUrl`
- 运行期覆盖：NVS 命名空间 `study`，键 `base_url`（语音说「把后端地址改成 …」→
  `self.study.set_backend` 工具）

### 为什么是 30082 这个地址

| 候选 | 结果 |
|---|---|
| `http://192.168.1.66:3000` | ❌ 旧 Node 后端已下线，端口关闭 |
| `http://student-study-ai-agent-dev.home.arpa` | ❌ 该域名靠 **Windows hosts 文件**解析，ESP32 解析不了 |
| `http://192.168.1.66:8080` | ❌ 那是 **prod 前端**，代理到 prod 后端，没有 `/api/eink/audio` |
| `http://192.168.1.66:30081`（前端 NodePort） | ⚠️ 能用，但多一跳 nginx，且已还原 |
| **`http://192.168.1.66:30082`（后端 NodePort）** | ✅ 后端直连，少一跳，已验证队列与音频 |

## ③ 服务端插件访问的学习后端（与设备无关）

`get_homework` 插件跑在集群里，走 **ClusterIP**，与设备用的 NodePort 是同一个服务：

| 用途 | 地址 | 配置位置 |
|---|---|---|
| 今日作业汇总 | `http://10.43.215.87/api/home/summary` | 插件环境变量 `HOMEWORK_API_BASE` |

> 设备用 `192.168.1.66:30082`，插件用 `10.43.215.87`，两者指向同一个后端，
> 只是网络位置不同（局域网 vs 集群内）。改后端端口时两处都要动。

## ④ 局域网发现与配网

| 用途 | 说明 |
|---|---|
| Wi-Fi 配网 | 设备开热点 `Xiaozhi-XXXX`，手机连上后访问 `192.168.4.1` |
| 不依赖互联网 | 全部为局域网地址，无外网依赖 |

## 排查顺序

1. `ping 192.168.1.66` → 通不通
2. 语音问题：看 OTA 是否 200（`curl -X POST :8003/xiaozhi/ota/`），再看 WS 8000
3. 内容问题：`curl http://192.168.1.66:30082/api/home/summary` 看是否 200
4. 音频问题：`curl -o t.ogg "http://192.168.1.66:30082/api/eink/audio?subject=chinese&id=4818"`
   → 必须是 OGG 且 `OpusHead` 里 `channels=1`、`rate=24000`
5. 串口日志里搜 `Study: study controller ready, backend ...` 确认设备实际用的地址
