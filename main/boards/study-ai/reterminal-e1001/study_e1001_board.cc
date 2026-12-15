#include "wifi_board.h"

#include "application.h"
#include "button.h"
#include "codecs/no_audio_codec.h"
#include "config.h"
#include "display/epd_display/epd_display_75.h"
#include "study/study_controller.h"

#include <driver/gpio.h>
#include <esp_log.h>

#define TAG "StudyE1001"

/**
 * 学生学习助手 on the Seeed reTerminal E1001.
 *
 * Differences from the breadboard variant:
 *   - the 7.5" UC8179 panel is on Seeed's fixed pins;
 *   - the microphone is the onboard PDM part and needs its power rail enabled;
 *   - there is no audio amplifier on board, so a MAX98357A has to be wired to
 *     the expansion header (DIN/BLCK/LRC = GPIO46/18/17);
 *   - only the KEY0 button has a documented GPIO.
 */
class StudyE1001Board : public WifiBoard {
private:
    Button boot_button_;
    Epaper75Display display_;
    bool startup_home_pending_ = true;

    void InitializeMicPower() {
        gpio_config_t config = {};
        config.intr_type = GPIO_INTR_DISABLE;
        config.mode = GPIO_MODE_OUTPUT;
        config.pin_bit_mask = 1ULL << AUDIO_MIC_PWR_EN_PIN;
        config.pull_down_en = GPIO_PULLDOWN_DISABLE;
        config.pull_up_en = GPIO_PULLUP_DISABLE;
        ESP_ERROR_CHECK(gpio_config(&config));
        gpio_set_level(AUDIO_MIC_PWR_EN_PIN, 1);
    }

    void InitializeDisplay() {
        display_.Initialize();
        display_.SetPartialRefreshEnabled(EPD_ENABLE_PARTIAL_REFRESH != 0);
        display_.SetStatus("starting");
    }

    void InitializeButtons() {
        boot_button_.OnClick([this]() {
            auto& app = Application::GetInstance();
            if (app.GetDeviceState() == kDeviceStateStarting) {
                EnterWifiConfigMode();
                return;
            }
            app.ToggleChatState();
        });
    }

public:
    StudyE1001Board()
        : boot_button_(BOOT_BUTTON_GPIO),
          display_(Epaper75Display::Pins{EPD_SPI_HOST, EPD_SPI_SCK_PIN, EPD_SPI_MOSI_PIN,
                                         EPD_SPI_CS_PIN, EPD_DC_PIN, EPD_RST_PIN, EPD_BUSY_PIN,
                                         EPD_BUSY_ACTIVE_LOW != 0}) {
        InitializeMicPower();
        InitializeDisplay();
        InitializeButtons();

        StudyController::GetInstance().Initialize(&display_);
        StudyController::GetInstance().RegisterMcpTools();
        ESP_LOGI(TAG, "board initialized");
    }

    virtual AudioCodec* GetAudioCodec() override {
        static NoAudioCodecSimplexPdm audio_codec(AUDIO_INPUT_SAMPLE_RATE, AUDIO_OUTPUT_SAMPLE_RATE,
                                                  AUDIO_I2S_SPK_BCLK_PIN, AUDIO_I2S_SPK_WS_PIN,
                                                  AUDIO_I2S_SPK_DOUT_PIN, AUDIO_PDM_MIC_CLK_PIN,
                                                  AUDIO_PDM_MIC_DIN_PIN);
        return &audio_codec;
    }

    virtual Display* GetDisplay() override { return &display_; }

    void OnNetworkConnected() override {
        if (!startup_home_pending_) {
            return;
        }
        startup_home_pending_ = false;
        StudyController::GetInstance().ShowHome();
    }
};

DECLARE_BOARD(StudyE1001Board);
