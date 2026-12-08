# Student Study AI — 1.8 寸 TFT 小屏版（ESP32-S3 N16R8）

墨水屏到手前的过渡硬件：**学习会话、后端客户端、MCP 工具、番茄钟、音频与墨水屏版
完全同一套代码**，只把显示换成 1.8 寸 128×160 ST7735。

- 板级标识：`type = study-tft-18`，`manufacturer = study-ai`
- 目标芯片：`esp32s3`，16MB Flash + 8MB PSRAM
- 构建：`python scripts/build.py study-ai/study-s3-tft18`

## 它能验证什么、不能验证什么

| 能验证 | 不能验证 |
|---|---|
| Wi-Fi 配网、语音唤醒与对话 | 墨水屏初始化时序、BUSY 极性 |
| 拉队列、整页下载、ETag/304 | 整页位图的实际观感与可读性 |
| 按键翻题、答案切换 | 局刷（窗口刷新）反色/残影 |
| MCP 工具（`self.study.*`、`self.pomodoro.*`） | 状态条在 800×480 上的排版 |
| 番茄钟计时、听写播放通路 | |

128×160 显示不下 800×480 的整页，所以这块屏**不画页面**：翻页成功时弹一个
`3/17 Q` 这样的小提示（`Q` 题目 / `A` 答案），页面内容仍照常从后端下载并写入
日志，用于验证 HTTP 与缓存链路。真正的页面显示等墨水屏到了用
`study-ai/study-s3-epaper75` 那个变体。

## 接线

### 屏幕（ST7735，4 线 SPI）

| 面板 | ESP32-S3 | 说明 |
|---|---|---|
| SCL / SCK | GPIO12 | SPI2 时钟 |
| SDA / MOSI | GPIO11 | 单向数据 |
| CS | GPIO10 | 片选 |
| DC / A0 | GPIO9 | 命令/数据选择 |
| RES / RST | GPIO8 | 复位 |
| BL / LED | GPIO7 | 背光（PWM） |
| VCC / GND | 3V3 / GND | 部分模块标 3.3~5V，按模块标注 |

### 音频（与墨水屏版相同）

| 外设 | 外设引脚 | ESP32-S3 |
|---|---|---|
| INMP441 | SCK / WS / SD | GPIO18 / GPIO17 / GPIO16 |
| MAX98357A | BCLK / LRC / DIN | GPIO18 / GPIO17 / GPIO15 |

INMP441 的 `L/R` 接 GND，`VDD` 接 3V3；MAX98357A `VIN` 接 5V，`SD` 悬空。

### 按键

| 功能 | GPIO |
|---|---|
| BOOT（板载） | GPIO0 |
| 上一题 / 长按音量− | GPIO4 |
| 下一题 / 长按音量+ | GPIO5 |
| 答案切换 / 长按听写 | GPIO6 |

## 显示异常时先改这几个宏

不同批次的 1.8 寸 ST7735 模块区别很大，`config.h` 里这几个值决定画面是否正确：

| 现象 | 调整 |
|---|---|
| 画面上下/左右颠倒 | `DISPLAY_MIRROR_X` / `DISPLAY_MIRROR_Y` |
| 颜色反相（黑变白） | `DISPLAY_INVERT_COLOR` |
| 红蓝互换 | `DISPLAY_RGB_ORDER` → `LCD_RGB_ELEMENT_ORDER_BGR` |
| 画面偏出可见区 | `DISPLAY_OFFSET_X` / `DISPLAY_OFFSET_Y`（常见 0 或 1/2） |

## 构建与烧录

```powershell
. .\scripts\activate_idf.ps1
python scripts/build.py study-ai/study-s3-tft18 --language zh-CN --wake-word nihaoxiaozhi
python -m esptool --chip esp32s3 -p COM3 -b 460800 write-flash 0x0 build/merged-binary.bin
```

烧完串口应能看到：

```
StudyTft18: 1.8 inch TFT ready (128x160)
Study: study controller ready, backend http://192.168.1.66:3000, timer step 300s
StudyTft18: board initialized
```

按键翻页时打印 `page shown: item 32 (question) 1/17`，屏幕上同时弹出 `1/17 Q`。
