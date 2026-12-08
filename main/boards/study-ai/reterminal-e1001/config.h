#ifndef _BOARD_CONFIG_H_
#define _BOARD_CONFIG_H_

#include <driver/gpio.h>

// ===========================================================================
// reTerminal E1001 (Seeed "TRMNL" style terminal): ESP32-S3, 8MB PSRAM,
// 32MB flash, 7.5 inch 800x480 monochrome e-paper (UC8179), onboard PDM
// microphone, buzzer (no amplifier), 8-pin expansion header.
//
// Audio output is NOT onboard: wire a MAX98357A to the expansion header.
//   header pin 3 = GPIO46 -> DIN
//   header pin 5 = GPIO17 -> LRC
//   header pin 6 = GPIO18 -> BCLK
//   header pin 1 = 3V3   -> VIN   (5V would be louder; 3V3 is what the header has)
//   header pin 2 = GND   -> GND
//   speaker on +/-
// ===========================================================================

// E-paper panel, exact pins from Seeed's Setup520 (BOARD_SCREEN_COMBO 520).
#define EPD_SPI_HOST SPI2_HOST
#define EPD_SPI_SCK_PIN GPIO_NUM_7
#define EPD_SPI_MOSI_PIN GPIO_NUM_9
#define EPD_SPI_CS_PIN GPIO_NUM_10
#define EPD_DC_PIN GPIO_NUM_11
#define EPD_RST_PIN GPIO_NUM_12
#define EPD_BUSY_PIN GPIO_NUM_13
// Same UC8179 family as the Waveshare 7.5" V2 panel; if the panel either
// refreshes instantly or stalls for the 20 s timeout, flip this.
#define EPD_BUSY_ACTIVE_LOW 1
#define EPD_ENABLE_PARTIAL_REFRESH 0

// ---------------------------------------------------------------------------
// Audio: onboard PDM microphone + external I2S amplifier on the header.
// ---------------------------------------------------------------------------
#define AUDIO_INPUT_SAMPLE_RATE 16000
#define AUDIO_OUTPUT_SAMPLE_RATE 24000

#define AUDIO_MIC_PWR_EN_PIN GPIO_NUM_38  // must be driven high to power the mic
#define AUDIO_PDM_MIC_CLK_PIN GPIO_NUM_42
#define AUDIO_PDM_MIC_DIN_PIN GPIO_NUM_41

#define AUDIO_I2S_SPK_BCLK_PIN GPIO_NUM_18  // header pin 6
#define AUDIO_I2S_SPK_WS_PIN GPIO_NUM_17    // header pin 5
#define AUDIO_I2S_SPK_DOUT_PIN GPIO_NUM_46  // header pin 3

// ---------------------------------------------------------------------------
// Buttons. The device has KEY0 (the "refresh" key) and two navigation keys;
// only KEY0's GPIO is documented, so it drives the chat toggle and everything
// else is done by voice. Add buttons to GPIO2 / GPIO20 if you need them.
// ---------------------------------------------------------------------------
#define BOOT_BUTTON_GPIO GPIO_NUM_3

#endif  // _BOARD_CONFIG_H_
