# 模块设计：构建、发布与运维

> 对应代码：`scripts/build.py`、`scripts/build_default_assets.py`、
> `scripts/publish_study_firmware.ps1`、`scripts/flash_study_firmware.ps1`、
> `deploy/local/`、`deploy/k3s/`、`scripts/study_logs.sh`、
> `scripts/study_log_server.py`。

## 1. 构建

环境：ESP-IDF `release/v6.1`（本机在
`/home/itrice/projects/SSAA/toolchain/esp-idf`，用 `source export.sh`）。

```sh
python3 scripts/build.py study-ai/study-s3-tft18 --name study-tft-18 \
  --language zh-CN --wake-word nihaoxiaozhi \
  --ota-url http://192.168.1.111:8003/xiaozhi/ota/ \
  --artifacts /mnt/extend/WorkingExtend/esp32-bin
```

`scripts/build.py` 负责：

- 从板级 `config.json` 读 `manufacturer/type/version/target/builds`，
  合并 `sdkconfig_append` 与命令行覆盖（语言、唤醒词、OTA URL、build options）；
- 校验所选符号在最终 `sdkconfig` 中生效（`_validate_configured_symbols`）；
- 重新生成 `sdkconfig`（每次构建从干净配置开始，模型默认全关）；
- 设置 `XIAOZHI_PROJECT_VER` → 进入 app descriptor；
- `idf.py build` → `merge-bin` → 可选复制版本化产物。

## 2. 版本与产物命名

- 板级 `config.json` 写 `"version": "0.1.0"`；
- 构建时追加 `yyyymmddHHMM`：`0.1.0.202612101515`；
- 版本是纯数字点分，OTA 比较可正确判断“更新”；
- 串口启动日志：`Firmware study-tft-18/0.1.0.202612101515`；
- `--artifacts DIR` 产出：
  - `study-ai-study-tft-18_v0.1.0.202612101515_app.bin`
  - `study-ai-study-tft-18_v0.1.0.202612101515_merged.bin`
- 没写 `version` 的板沿用仓库默认 `2.6.0`，不影响原有发布脚本。

共享盘发布：`scripts/publish_study_firmware.ps1` 依次构建四块 study 板
（`study-tft-18`、`study-epaper-75`、`study-epaper-75-simplex`、`reterminal-e1001`），
把版本化镜像写入 `\\192.168.1.66\Extend\WorkingExtend\esp32-bin` 并刷新
`SHA256SUMS.txt`。

## 3. 烧录

| 镜像 | 偏移 | 何时用 |
|---|---|---|
| `merged.bin` | `0x0` | 首次/大版本；会覆盖 NVS，可能丢 Wi-Fi |
| `xiaozhi.bin`（app） | `0x20000`（16m 表 ota_0） | 只改代码，保留 Wi-Fi |
| `generated_assets.bin` | `0x800000`（16m 表） | **换唤醒引擎/模型、换字体** |

- 16MB 板：`partitions/v2/16m.csv`（ota_0 `0x20000`，assets `0x800000` 8MB）；
- E1001 32MB 板：`partitions/v2/32m.csv`（app 各 4MB，assets `0xA00000` 16MB），
  烧录要带 `--flash-size 32MB`。
- **只烧 app 会让应用与 assets 里的模型不一致**，AFE 会静默退回其他引擎——
  换唤醒词时必须烧 merged 或单独烧 assets。
- `scripts/flash_study_firmware.ps1` 默认选共享盘上最新的版本化 merged 镜像；
  `-AppOnly` 只写 app 偏移。

OTA：启动时 POST `/xiaozhi/ota/`，回包里的 `websocket.url` 决定连接地址；
NVS `wifi.ota_url` 优先于编译默认值。换服务器时要在配网页清空或擦 NVS。

## 4. 本机开发服务端（WSL Docker）

目录 `deploy/local/xiaozhi-server/`：

| 文件 | 作用 |
|---|---|
| `docker-compose.yml` | 官方镜像 + 本机配置 + 补丁挂载 |
| `data/.config.yaml`（不入库） | 模型、人设、唤醒词、端口、Intent |
| `study_mode.py` / `receiveAudioHandle.py` | 学习闸门（覆盖上游同名文件） |
| `../../k3s/.../plugins/get_homework.py` | 作业工具（与 k3s 共用源码） |
| `tools/study_gate_sim.py` / `fake_device_test.py` | 回归测试 |
| `systemd/mnt-extend.service` + `mount-extend.sh` | 开机挂载共享盘 |

启动/重启：

```bash
wsl.exe -u root -- bash -c 'cd /home/itrice/projects/SSAA/Student-Study-AI-esp32 && \
  docker compose -f deploy/local/xiaozhi-server/docker-compose.yml up -d'
wsl.exe -u root -- bash -c 'docker restart xiaozhi-server-local'
```

局域网访问：WSL2 NAT，本机 Windows 用 `TcpRelay.exe` 把 `192.168.1.111`
的 8000/8003 转发到 WSL IP；WSL 重启后 IP 会变、转发不会自动启动——
这是“设备连不上但服务端正常”的最常见原因。

## 5. k3s 服务端（.66）

| 用途 | 地址 |
|---|---|
| OTA | `http://192.168.1.66:8003/xiaozhi/ota/` |
| WebSocket | `ws://192.168.1.66:8000/xiaozhi/v1/` |

配置与补丁通过 Secret/ConfigMap 挂载：

- `xiaozhi-config`（`data/.config.yaml`）；
- `xiaozhi-plugin-homework`（`get_homework.py`）；
- `xiaozhi-study-guard`（`study_mode.py` + `receiveAudioHandle.py`）。

改补丁后必须“更新 ConfigMap + 滚动重启”，只烧固件不生效。
集群里也踩过的坑：Pod DNS、模型目录整目录挂载会遮住镜像自带文件、
镜像源用 daocloud。

## 6. 日志与排障

统一落在共享盘 `/mnt/extend/WorkingExtend/esp32-logs`：

| 文件 | 来源 |
|---|---|
| `xiaozhi-server.log` | 服务端 loguru，10 MB 轮转 / 30 天 |
| `serial-capture.log` | 设备串口（Windows 上跑 `scripts/serial_capture.ps1`） |

查看方式：

```bash
./scripts/study_logs.sh          # 过滤学习/工具/错误
./scripts/study_logs.sh -a       # 全部
python3 scripts/study_log_server.py   # 局域网只读网页，8090 端口
```

共享盘挂载：`mnt-extend.service` 在 Docker 之前用 `net.exe use Z:` +
`drvfs` 挂载；如果 Docker 先启动，会把 `/mnt/extend` 建成空目录，
容器日志写到本地而共享盘“停更”——此时要挂载后
`docker compose up -d --force-recreate`（`restart` 不会重绑）。

## 7. 健康检查

```bash
# OTA 是否可达
curl -X POST http://192.168.1.111:8003/xiaozhi/ota/ \
  -H 'Device-Id: 02:00:00:00:00:02' -H 'Client-Id: 11111111-2222-4333-8444-555555555555' \
  -H 'Content-Type: application/json' -d '{"version":2}'

# WebSocket 握手（应返回 101）
curl -i http://192.168.1.111:8000/xiaozhi/v1/ \
  -H 'Connection: Upgrade' -H 'Upgrade: websocket' \
  -H 'Sec-WebSocket-Version: 13' -H 'Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ=='

# 学习后端
curl http://192.168.1.66:3000/api/home/summary
```

设备侧：串口搜 `Firmware`、`study controller ready, backend …`、
`Model 0:`、`After AFE create`。

## 8. 发布检查单

1. `python3 -m unittest discover -s scripts/tests -v` 通过；
2. 构建目标板，核对 `wake_word:`、`firmware_version:`、`sdkconfig_append`；
3. 产物复制到共享盘，`SHA256SUMS.txt` 已刷新；
4. 真机烧录后核对串口版本号与 `Model 0`；
5. 验证唤醒、对话、学习入口、听写一轮、结束；
6. 服务端日志确认闸门生效、无 `TypeError`、无超时；
7. 记录到问题反馈的“处理记录”。
