#ifndef _BOARD_CONFIG_H_
#define _BOARD_CONFIG_H_

#include <driver/gpio.h>

// ---------------------------------------------------------------------------
// Pins deliberately match the official bread-compact-wifi-lcd board, because
// that is the wiring an existing 1.8" ST7735 + INMP441 + MAX98357A breadboard
// in this project already uses. Do not "improve" them without rewiring.
// ---------------------------------------------------------------------------

// Audio: two independent I2S buses (simplex), same split as the official board.
#define AUDIO_INPUT_SAMPLE_RATE 16000
#define AUDIO_OUTPUT_SAMPLE_RATE 24000

#define AUDIO_I2S_MIC_GPIO_WS GPIO_NUM_4
#define AUDIO_I2S_MIC_GPIO_SCK GPIO_NUM_5
#define AUDIO_I2S_MIC_GPIO_DIN GPIO_NUM_6

#define AUDIO_I2S_SPK_GPIO_DOUT GPIO_NUM_7
#define AUDIO_I2S_SPK_GPIO_BCLK GPIO_NUM_15
#define AUDIO_I2S_SPK_GPIO_LRCK GPIO_NUM_16

// Display: 1.8 inch 128x160 ST7735, driven through the ST7789 compatible
// command set used elsewhere in this repository.
#define DISPLAY_SPI_HOST SPI2_HOST
#define DISPLAY_SCLK_PIN GPIO_NUM_21
#define DISPLAY_MOSI_PIN GPIO_NUM_47
#define DISPLAY_CS_PIN GPIO_NUM_41
#define DISPLAY_DC_PIN GPIO_NUM_40
#define DISPLAY_RST_PIN GPIO_NUM_45
#define DISPLAY_BACKLIGHT_PIN GPIO_NUM_42

#define DISPLAY_WIDTH 128
#define DISPLAY_HEIGHT 160
#define DISPLAY_MIRROR_X true
#define DISPLAY_MIRROR_Y true
#define DISPLAY_SWAP_XY false
#define DISPLAY_INVERT_COLOR false
#define DISPLAY_RGB_ORDER LCD_RGB_ELEMENT_ORDER_RGB
#define DISPLAY_OFFSET_X 0
#define DISPLAY_OFFSET_Y 0
#define DISPLAY_BACKLIGHT_OUTPUT_INVERT false
#define DISPLAY_SPI_MODE 0

// ---------------------------------------------------------------------------
// Only the on-board BOOT key is wired. GPIO4/5/6 belong to the microphone, so
// the previous extra buttons are gone; page turning and the pomodoro are driven
// by voice through the MCP tools.
// ---------------------------------------------------------------------------
#define BOOT_BUTTON_GPIO GPIO_NUM_0

#endif  // _BOARD_CONFIG_H_
