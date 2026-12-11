# 学生学习助手 · 项目文档

本目录是 **Student-Study-AI-esp32** 的项目级文档，覆盖 ESP32 固件、
xiaozhi-server 学习模式补丁、学习后端契约和部署运维。代码仍在原仓库位置，
这里只放设计说明、问题反馈和决策记录。

问题反馈此前记录在共享盘 `/mnt/extend/WorkingExtend/ProjectDocuments/issues/esp32-issues.md`，
2026-12-11 起以本目录的 [`issues/esp32-issues.md`](issues/esp32-issues.md)
为维护位置，旧记录已原样保留。

## 目录

| 路径 | 内容 | 详细程度 |
|---|---|---|
| [`design/overall-design.md`](design/overall-design.md) | 总体设计：系统角色、模式、拓扑、关键决策 | 概要 |
| [`design/wake-word-design.md`](design/wake-word-design.md) | 唤醒词设计方案：把「你好小智」换成「你好小布」的路线与取舍 | 专题设计 |
| [`design/modules/device-firmware.md`](design/modules/device-firmware.md) | 固件分层、状态机、音频、学习控制器、MCP 工具、板级变体 | 细节 |
| [`design/modules/server-study-gate.md`](design/modules/server-study-gate.md) | 服务端学习模式闸门：状态机、命令白名单、TTS/MCP 时序 | 细节 |
| [`design/modules/study-content-and-backend.md`](design/modules/study-content-and-backend.md) | 听写/数学内容链路、学习后端接口与缓存 | 细节 |
| [`design/modules/display-pipeline.md`](design/modules/display-pipeline.md) | 墨水屏整页显示、状态条、局刷、TFT 过渡屏 | 细节 |
| [`design/modules/homework-tool.md`](design/modules/homework-tool.md) | 「今天还有哪些任务」插件：契约、异常处理、部署 | 细节 |
| [`design/modules/build-release-and-ops.md`](design/modules/build-release-and-ops.md) | 构建、版本、烧录、OTA、本机服务端、日志 | 细节 |
| [`issues/esp32-issues.md`](issues/esp32-issues.md) | 问题反馈与需求记录（按日期追加） | 记录 |

## 设计文档怎么读

- **总体设计**只回答“系统由谁组成、各角色负责什么、为什么这样分工”。
  不展开函数、字段和时序。
- **模块设计**回答“这个模块内部怎么工作、边界在哪、踩过哪些坑”。
  需要改代码时先看对应模块。
- **代码和接口以仓库当前实现为准**。本文档记录设计意图和已验证事实；
  如果文档与代码不一致，先核对代码，再更新文档。

建议阅读顺序：

1. 先看总体设计，建立设备、语音服务端、学习后端三者的关系。
2. 再看与当前任务相关的模块设计。
3. 改唤醒词、音频链路时，单独看唤醒词设计方案。
4. 排查线上问题前，先看问题反馈里是否已有同样现象。

## 问题反馈约定

- 新问题**追加在** [`issues/esp32-issues.md`](issues/esp32-issues.md) 的**最上方**，
  保留旧记录，不覆盖。
- 每条至少写清：日期、固件版本或提交号、设备（板型）、现象、复现步骤、期望行为。
- 有串口日志、服务端日志、截图时，把关键行贴进来，或给出共享盘位置。
- 修复后在原条目下方补“处理记录”，不要删除原描述。

模板：

```markdown
### 2026/MM/DD

设备/板型：
固件版本：`study-ai-study-tft-18_v0.1.0.YYYYMMDDHHMM_app.bin` 或提交号：
现象：
复现步骤：
期望：
日志/截图：

处理记录：
```

## 与仓库既有文档的关系

`docs/` 下已有若干实现期设计文档，本项目文档不复制它们的全部内容，
只保留结论和入口：

| 既有文档 | 用途 |
|---|---|
| `docs/study-device-design_zh.md` | 学习终端硬件与后端契约的第一版设计 |
| `docs/study-mode-design_zh.md` | 设备端学习模式的第一版方案（后被服务端闸门取代） |
| `docs/dictation-voice-design_zh.md` | 听写接口、音频格式与判分方案 |
| `docs/study-device-stability_zh.md` | MultiNet 唤醒词导致 Cache error 的完整排查 |
| `docs/esp32-services_zh.md` | 设备会连接的所有网络目标 |
| `docs/custom-board_zh.md` | 新增板级的官方教程 |
| `main/audio/README.md` | 音频服务与引擎架构 |
| `deploy/local/README.md` | 本机 xiaozhi-server 的启动、日志与排障 |
| `deploy/k3s/xiaozhi-server/README.md` | k3s 部署、插件与学习闸门 |

## 维护

- 设计变更时先改对应模块文档，再改总体设计里的决策表。
- 新增板级、协议接口、服务端状态机分支时，同步更新模块文档和问题记录。
- 文档中的地址、版本号、模型名都是**部署/构建时事实**，换环境后要核对。
