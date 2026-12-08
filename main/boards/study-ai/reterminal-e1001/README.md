# Student Study AI — reTerminal E1001（学生学习助手）

Seeed reTerminal E1001 是一款成品墨水屏终端，硬件底子很适合做学习机：
ESP32-S3 + 8MB PSRAM、**32MB Flash**、7.5 寸 800×480 单色墨水屏（UC8179，
**支持局刷**）、板载 **PDM 麦克风**、2000mAh 电池与电量计、PCF8563 RTC、SD 卡槽。

- 板级标识：`type = reterminal-e1001`，`manufacturer = study-ai`
- 构建：`python scripts/build.py study-ai/reterminal-e1001 --language zh-CN --wake-word nihaoxiaozhi`

## 音频：麦克风有，喇叭没有

| 能力 | 状态 |
|---|---|
| 录音（PDM 麦克风） | ✅ 板载，CLK=GPIO42、DATA=GPIO41、电源使能=GPIO38（必须拉高） |
| 放音（扬声器） | ❌ 板上只有蜂鸣器，**必须外接 I2S 功放** |

所以要接一个 MAX98357A 到 8-pin 扩展口：

| MAX98357A | 扩展口引脚 | ESP32-S3 |
|---|---|---|
| DIN | 3 | GPIO46 |
| LRC | 5 | GPIO17 |
| BCLK | 6 | GPIO18 |
| VIN | 1 | 3V3（想要更大音量可另找 5V 焊点） |
| GND | 2 | GND |
| 喇叭 | +/− | 4~8Ω 小喇叭 |

扩展口完整定义（从下往上 1→8）：`3V3 / GND / GPIO46 / GPIO2 / GPIO17(TX1) /
GPIO18(RX1) / GPIO20(SCL) / GPIO19(SDA)`。注意 19/20 是板载 I2C（RTC + 温湿度），
本固件不使用，可改作它用。

> 用 3V3 给 MAX98357A 供电时，音量上限明显低于 5V，属于正常现象。

## 功放怎么接（优先免焊）

**先别动烙铁。** 扩展口是排针，直接插杜邦线或压好的端子就能用，这是风险最低的方案；
只有你想把模块固定到机身里、或者要长期稳定运行时，才需要焊接。

### 方案 A：免焊（推荐先做这一步）

1. 断电：背面电源开关拨到 OFF，拔掉 USB-C。
2. 准备一根 **6 芯杜邦线**（母头对公头），逐根插到扩展口 1/2/3/5/6 脚，
   另一头插 MAX98357A 的 VIN/GND/DIN/LRC/BCLK。
   注意扩展口是 2.54mm 排针时用 Dupont 母头；若是 JST 端子座，买对应间距的
   带线端子（常见 1.25mm / 2.0mm）。
3. 喇叭两根线接到模块的 `+` 和 `−`。
4. 通电，跑一次语音播放确认。

### 方案 B：焊接（要固定进机身时）

| 步骤 | 要点 |
|---|---|
| 1. 选线 | 用 28~30AWG 硅胶软线，5 根剪成 8~10cm |
| 2. 上锡 | 每根线头先蘸松香、上薄锡；扩展口对应焊盘也点一小点锡 |
| 3. 焊接 | 烙铁 320~340℃，每点 ≤2 秒；相邻脚容易连锡（见下） |
| 4. 检查 | 万用表蜂鸣档逐对测相邻脚，确认没有短路 |
| 5. 固定 | 热熔胶/UV 胶把线束固定在排针根部，避免拉拽扯断焊盘 |
| 6. 走线 | 从扩展口开口处引出，避开屏幕 FPC 和电池 |

**最容易焊坏的地方**：`LRC=5脚(GPIO17)` 与 `BCLK=6脚(GPIO18)` 是相邻脚，
`DIN=3脚(GPIO46)` 与 `4脚(GPIO2)` 也相邻。手工一根根焊很容易搭锡短路。
更稳的做法是买一个 **8P 排母/端子座**，把线焊在座子上，再把座子插到扩展口——
完全不碰主板焊盘。

### 电源与抗干扰

- 模块 VIN 与 GND 之间并一个 **100µF 电解 + 0.1µF 瓷片**，越靠近模块越好；
  没有这个，大音量时容易把 3V3 拉低，表现为**屏幕重刷、设备重启**。
- 信号线（DIN/LRC/BCLK）与喇叭线分开走，不要捆在一起。
- 喇叭线尽量短（<10cm），否则功放输出会像天线一样干扰 Wi-Fi。
- 3V3 只适合中小音量；要更大声，从 USB-C 的 VBUS 取 5V（需要自己找焊点，
  且要确认整机电流不超 USB 供电能力）。

### 喇叭与接线禁忌

- MAX98357A 是 **BTL 桥接输出**：喇叭只能接在 `+` 和 `−` 两端，
  **任何一端都不能接 GND**，否则会烧功放。
- 用 4Ω 3W 或 8Ω 2W 的 28~40mm 小喇叭；8Ω 更省电、发热更小。
- 模块的 `SD`（shutdown）脚悬空即为常开；接 GND 会静音，可用于调试。

### 装好后怎么确认

1. 串口应打印 `StudyE1001: board initialized` 且没有 reboot/panic。
2. 说唤醒词，听到应答即成功。
3. 若听到"沙沙"噪声但没人声：先查 LRC/BCLK 是否插反（这两根互换是最常见错误）。
4. 若音量一大就重启：加去耦电容，或降低音量上限（见下）。

### 降低音量上限

功放用 3V3 供电、又和 e-paper 共用电源时，把默认音量压到 50 左右更稳
（`main/audio/audio_codec.h` 的 `output_volume_` 默认值是 70）。

## 屏幕

引脚来自 Seeed 官方 `Setup520_Seeed_reTerminal_E1001.h`：

| 面板 | ESP32-S3 |
|---|---|
| SCK | GPIO7 |
| MOSI | GPIO9 |
| CS | GPIO10 |
| DC | GPIO11 |
| RST | GPIO12 |
| BUSY | GPIO13 |

`config.h` 里 `EPD_BUSY_ACTIVE_LOW 1` 是默认值。首次上电如果出现
「立刻刷新完（画面花了）」或「卡 20 秒」，把它改成 `0`——这是唯一需要试一次的开关。

面板支持局刷，但 `EPD_ENABLE_PARTIAL_REFRESH` 仍默认关闭，先在整屏全刷下确认
时序正确，再打开局刷观察状态条是否反色。

## 按键

只有 KEY0（顶部的刷新键，GPIO3）有公开定义，映射为：启动阶段进配网，运行中
切换对话。翻题/看答案/番茄钟全部走语音 MCP 工具。需要实体键的话，可以把按钮
接到扩展口的 GPIO46 / GPIO2（本固件暂未占用）。

## 烧录

```powershell
. .\scripts\activate_idf.ps1
python scripts/build.py study-ai/reterminal-e1001 --language zh-CN --wake-word nihaoxiaozhi
python -m esptool --chip esp32s3 -p COM3 -b 460800 --flash-size 32MB write-flash 0x0 build/merged-binary.bin
```

这块板是 **32MB Flash**，分区用 `partitions/v2/32m.csv`（app 各 4MB、assets 16MB），
烧录参数里务必带 `--flash-size 32MB`。

> 官方固件会占用原有分区，刷入自定义固件后无法再从 SenseCraft 平台升级；
> 想恢复官方固件请用 Seeed 的网页烧录工具全量刷回。

## 串口

调试串口是 **UART1（TX=GPIO43 / RX=GPIO44，115200）**，走板载 USB-UART 桥，
不是 USB-CDC。`idf.py monitor` 默认会连上，如果看到乱码先确认波特率。

## 冒烟顺序

1. 只上电不接功放：屏幕应整屏刷白，串口出现 `StudyE1001: board initialized`。
2. 接功放与喇叭：播放提示音应能听到；听不到先查 VIN/GND 和 BCLK/LRC/DIN 的对应关系。
3. 语音对话：说唤醒词应能进入对话（麦克风电源使能已在板级代码里拉高）。
4. 后端联调：队列/整页下载见 `docs/study-device-design_zh.md`。
