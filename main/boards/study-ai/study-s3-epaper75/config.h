#ifndef _BOARD_CONFIG_H_
#define _BOARD_CONFIG_H_

#include <driver/gpio.h>

// ---------------------------------------------------------------------------
// Audio: INMP441 microphone + MAX98357A class-D amplifier on a shared I2S bus.
//
// INMP441: VDD 3V3, GND, L/R -> GND (left channel), SCK/WC/SD to the pins below.
// MAX98357A: VIN 5V, GND, BCLK/LRC/DIN shared with the microphone clocks,
//            SD left unconnected (module defaults to enabled).
// Both devices only drive their own data line, so sharing BCLK/WS is safe.
// ---------------------------------------------------------------------------
#define AUDIO_INPUT_SAMPLE_RATE 16000
#define AUDIO_OUTPUT_SAMPLE_RATE 24000

#define AUDIO_I2S_GPIO_BCLK GPIO_NUM_18
#define AUDIO_I2S_GPIO_WS GPIO_NUM_17
#define AUDIO_I2S_GPIO_DIN GPIO_NUM_16   // ESP32 input  <- INMP441 SD
#define AUDIO_I2S_GPIO_DOUT GPIO_NUM_15  // ESP32 output -> MAX98357A DIN

// ---------------------------------------------------------------------------
// Display: 7.5 inch 800x480 monochrome e-paper panel, UC8179 controller.
// 4-wire SPI, write only; BUSY is pulled up and driven low while refreshing.
// ---------------------------------------------------------------------------
#define EPD_SPI_HOST SPI2_HOST
#define EPD_SPI_SCK_PIN GPIO_NUM_12
#define EPD_SPI_MOSI_PIN GPIO_NUM_11
#define EPD_SPI_CS_PIN GPIO_NUM_10
#define EPD_DC_PIN GPIO_NUM_9
#define EPD_RST_PIN GPIO_NUM_8
#define EPD_BUSY_PIN GPIO_NUM_7
#define EPD_BUSY_ACTIVE_LOW 1
// Window refresh for the local status strip. Keep this off until the panel has
// been tested with the partial sequence on real hardware: a wrong polarity or
// window shows up as an inverted strip, not as a boot failure.
#define EPD_ENABLE_PARTIAL_REFRESH 0

// ---------------------------------------------------------------------------
// Buttons. All are wired to GND and use the internal pull-up.
// ---------------------------------------------------------------------------
#define BOOT_BUTTON_GPIO GPIO_NUM_0   // on-board BOOT key: config mode / chat
#define BUTTON_PREV_GPIO GPIO_NUM_4   // volume down
#define BUTTON_NEXT_GPIO GPIO_NUM_5   // volume up
#define BUTTON_ACTION_GPIO GPIO_NUM_6 // push to talk

// ---------------------------------------------------------------------------
// Battery sense (optional). Enable only after wiring a divider:
//   BAT+ --[100k]--+-- ADC pin
//                  |
//                [100k]
//                  |
//                 GND
// ---------------------------------------------------------------------------
#define ENABLE_BATTERY_MONITOR 0
#define BATTERY_ADC_PIN GPIO_NUM_1

#endif  // _BOARD_CONFIG_H_
