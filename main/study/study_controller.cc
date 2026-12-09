#include "study_controller.h"

#include <esp_heap_caps.h>
#include <esp_log.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#include <array>
#include <cstdio>
#include <memory>
#include <utility>

#include "application.h"
#include "audio_codec.h"
#include "board.h"
#include "http.h"
#include "mcp_server.h"
#include "ogg_demuxer.h"

#define TAG "Study"

namespace {

constexpr int kQueueLimit = 20;
constexpr int kWorkerStack = 6144;
constexpr int kCommandQueueDepth = 8;
constexpr int kPomodoroTickUs = 1000 * 1000;
constexpr int kPomodoroMaxMinutes = 120;
// A full e-paper refresh flashes for about three seconds, so without partial
// refresh the countdown is only repainted every five minutes.
constexpr int kPomodoroStepSecondsPartial = 60;
constexpr int kPomodoroStepSecondsFull = 300;
constexpr int kRetryDelayUs = 30LL * 1000 * 1000;
// One dictation round takes the backend's daily limit.
constexpr int kDictationMaxItems = 25;

}  // namespace

StudyController& StudyController::GetInstance() {
    static StudyController instance;
    return instance;
}

void StudyController::Initialize(StudyPageSink* sink) {
    if (sink_ != nullptr) {
        return;
    }
    sink_ = sink;

    frame_ = static_cast<uint8_t*>(
        heap_caps_malloc(StudyClient::kPageBytes, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT));
    if (frame_ == nullptr) {
        frame_ = static_cast<uint8_t*>(heap_caps_malloc(StudyClient::kPageBytes, MALLOC_CAP_8BIT));
    }
    if (frame_ == nullptr) {
        ESP_LOGE(TAG, "no memory for the page buffer");
        sink_ = nullptr;
        return;
    }

    commands_ = xQueueCreate(kCommandQueueDepth, sizeof(CommandMessage));
    if (commands_ == nullptr) {
        ESP_LOGE(TAG, "cannot create the study command queue");
        sink_ = nullptr;
        return;
    }

    if (xTaskCreate(WorkerEntry, "study", kWorkerStack, this, 3, &worker_) != pdPASS) {
        ESP_LOGE(TAG, "cannot start the study worker");
        sink_ = nullptr;
        return;
    }

    esp_timer_create_args_t timer_args = {};
    timer_args.callback = &PomodoroTickEntry;
    timer_args.arg = this;
    timer_args.name = "pomodoro";
    if (esp_timer_create(&timer_args, &pomodoro_timer_) != ESP_OK) {
        ESP_LOGW(TAG, "cannot create the pomodoro timer");
        pomodoro_timer_ = nullptr;
    }

    timer_args.callback = &RetryTimerEntry;
    timer_args.name = "study_retry";
    if (esp_timer_create(&timer_args, &retry_timer_) != ESP_OK) {
        ESP_LOGW(TAG, "cannot create the retry timer");
        retry_timer_ = nullptr;
    }

    partial_refresh_ = (sink != nullptr) && sink->SupportsPartialRefresh();

    ESP_LOGI(TAG, "study controller ready, backend %s, timer step %ds",
             StudyClient::GetInstance().base_url().c_str(),
             partial_refresh_ ? kPomodoroStepSecondsPartial : kPomodoroStepSecondsFull);
}

void StudyController::RegisterMcpTools() {
    auto& server = McpServer::GetInstance();

    server.AddTool("self.study.next", "Show the next item on the e-paper display.",
                   PropertyList(), [](const PropertyList&) -> ToolResult {
                       StudyController::GetInstance().Next();
                       return std::string("ok");
                   });

    server.AddTool("self.study.prev", "Show the previous item on the e-paper display.",
                   PropertyList(), [](const PropertyList&) -> ToolResult {
                       StudyController::GetInstance().Prev();
                       return std::string("ok");
                   });

    server.AddTool("self.study.toggle_answer",
                   "Flip the current item between its question page and its answer page.",
                   PropertyList(), [](const PropertyList&) -> ToolResult {
                       StudyController::GetInstance().ToggleAnswer();
                       return std::string("ok");
                   });

    server.AddTool("self.study.play_audio",
                   "Play the pre-generated audio of the current word or item (dictation).",
                   PropertyList(), [](const PropertyList&) -> ToolResult {
                       StudyController::GetInstance().PlayCurrentAudio();
                       return std::string("playing");
                   });

    server.AddTool(
        "self.study.set_backend",
        "Point the device at another study backend base URL, for example "
        "http://192.168.1.66:3000. The value is stored in NVS and survives reboots.",
        PropertyList({Property("url", kPropertyTypeString).SetMaxLength(128)}),
        [](const PropertyList& properties) -> ToolResult {
            const std::string url = properties["url"].value<std::string>();
            if (url.rfind("http://", 0) != 0 && url.rfind("https://", 0) != 0) {
                return std::unexpected(
                    std::string("url must start with http:// or https://"));
            }
            StudyClient::GetInstance().SetBaseUrl(url);
            StudyController::GetInstance().RequestQueueReload();
            return std::string("ok");
        });

    server.AddTool("self.study.reload", "Reload the study queue from the backend.",
                   PropertyList(), [](const PropertyList&) -> ToolResult {
                       StudyController::GetInstance().RequestQueueReload();
                       return std::string("reloading");
                   });

    server.AddTool("self.study.status", "Report what the study device is showing right now.",
                   PropertyList(), [](const PropertyList&) -> ToolResult {
                       return StudyController::GetInstance().DescribeStatus();
                   });

    server.AddTool("self.pomodoro.start", "Start a focus timer on the study device.",
                   PropertyList({Property("minutes", kPropertyTypeInteger, 25, 1,
                                          kPomodoroMaxMinutes)}),
                   [](const PropertyList& properties) -> ToolResult {
                       const int minutes = properties["minutes"].value<int>();
                       StudyController::GetInstance().StartPomodoro(minutes);
                       return std::string("started");
                   });

    server.AddTool("self.pomodoro.stop", "Stop the focus timer.", PropertyList(),
                   [](const PropertyList&) -> ToolResult {
                       StudyController::GetInstance().StopPomodoro();
                       return std::string("stopped");
                   });

    server.AddTool(
        "self.dictation.start",
        "开始语文或英语听写：设备会自己从后端取听写队列并逐个播放预生成的读音。"
        "subject 传 chinese 或 english；scope 传 new（今日新词，默认）或 review（到期复习）。"
        "重要：调用后只需回一句简短确认（例如“好的，开始听写”），"
        "绝对不要自己念出、列举或猜测任何词语，也不要承诺读几遍——词语由设备播放。",
        PropertyList({Property("subject", kPropertyTypeString),
                      Property("scope", kPropertyTypeString, "new")}),
        [](const PropertyList& properties) -> ToolResult {
            const std::string subject = properties["subject"].value<std::string>();
            const std::string scope = properties["scope"].value<std::string>();
            StudyController::GetInstance().StartDictation(subject, scope);
            return std::string("听写已开始，词语由设备播放，请简短确认即可");
        });

    server.AddTool("self.dictation.next",
                   "听写：播放下一个词。调用后简短确认，不要自己念词。", PropertyList(),
                   [](const PropertyList&) -> ToolResult {
                       StudyController::GetInstance().NextDictation();
                       return std::string("下一个词由设备播放");
                   });

    server.AddTool("self.dictation.prev",
                   "听写：回到上一个词并重读。调用后简短确认，不要自己念词。", PropertyList(),
                   [](const PropertyList&) -> ToolResult {
                       StudyController::GetInstance().PrevDictation();
                       return std::string("上一个词由设备播放");
                   });

    server.AddTool("self.dictation.repeat",
                   "听写：重读当前这个词。调用后简短确认，不要自己念词。", PropertyList(),
                   [](const PropertyList&) -> ToolResult {
                       StudyController::GetInstance().RepeatDictation();
                       return std::string("重读当前词");
                   });

    server.AddTool("self.dictation.stop", "听写：结束本次听写。", PropertyList(),
                   [](const PropertyList&) -> ToolResult {
                       StudyController::GetInstance().StopDictation();
                       return std::string("听写已结束");
                   });
}

void StudyController::RequestQueueReload() {
    Enqueue(Command::kReloadQueue);
}

void StudyController::Next() {
    Enqueue(Command::kNext);
}

void StudyController::Prev() {
    Enqueue(Command::kPrev);
}

void StudyController::ToggleAnswer() {
    Enqueue(Command::kToggleAnswer);
}

void StudyController::PlayCurrentAudio() {
    Enqueue(Command::kPlayAudio);
}

void StudyController::StartPomodoro(int minutes) {
    Enqueue(Command::kStartPomodoro, minutes);
}

void StudyController::StopPomodoro() {
    Enqueue(Command::kStopPomodoro);
}

void StudyController::StartDictation(const std::string& subject, const std::string& scope) {
    {
        std::lock_guard<std::mutex> guard(mutex_);
        pending_subject_ = subject;
        pending_scope_ = scope.empty() ? "new" : scope;
    }
    Enqueue(Command::kDictationStart);
}

void StudyController::NextDictation() {
    Enqueue(Command::kDictationNext);
}

void StudyController::PrevDictation() {
    Enqueue(Command::kDictationPrev);
}

void StudyController::RepeatDictation() {
    Enqueue(Command::kDictationRepeat);
}

void StudyController::StopDictation() {
    Enqueue(Command::kDictationStop);
}

void StudyController::Enqueue(Command command, int value) {
    if (commands_ == nullptr) {
        return;
    }
    CommandMessage message;
    message.command = command;
    message.value = value;
    if (xQueueSend(commands_, &message, 0) != pdTRUE) {
        ESP_LOGW(TAG, "command queue full, dropping %d", static_cast<int>(command));
    }
}

void StudyController::WorkerEntry(void* arg) {
    static_cast<StudyController*>(arg)->WorkerLoop();
}

void StudyController::WorkerLoop() {
    CommandMessage message;
    while (true) {
        if (xQueueReceive(commands_, &message, portMAX_DELAY) != pdTRUE) {
            continue;
        }
        Handle(message.command, message.value);
    }
}

void StudyController::PomodoroTickEntry(void* arg) {
    auto* self = static_cast<StudyController*>(arg);
    bool enqueue = false;
    {
        std::lock_guard<std::mutex> guard(self->mutex_);
        if (!self->pomodoro_running_) {
            return;
        }
        if (self->pomodoro_remaining_s_ > 0) {
            self->pomodoro_remaining_s_--;
        }
        const int step = self->partial_refresh_ ? kPomodoroStepSecondsPartial
                                                : kPomodoroStepSecondsFull;
        if (self->pomodoro_remaining_s_ == 0 || self->pomodoro_remaining_s_ % step == 0) {
            enqueue = true;
        }
    }
    if (enqueue) {
        self->Enqueue(Command::kPomodoroTick);
    }
}

void StudyController::RetryTimerEntry(void* arg) {
    auto* self = static_cast<StudyController*>(arg);
    self->Enqueue(Command::kReloadQueue);
}

void StudyController::ScheduleRetry() {
    if (retry_timer_ == nullptr) {
        return;
    }
    retry_count_++;
    esp_timer_stop(retry_timer_);
    esp_timer_start_once(retry_timer_, static_cast<uint64_t>(kRetryDelayUs));
    ESP_LOGW(TAG, "study backend unreachable, retrying in %d s (attempt %d)", 30, retry_count_);
}

void StudyController::CancelRetry() {
    if (retry_timer_ != nullptr) {
        esp_timer_stop(retry_timer_);
    }
    retry_count_ = 0;
}

const StudyItem* StudyController::CurrentItemLocked() const {
    if (index_ < 0 || index_ >= static_cast<int>(queue_.items.size())) {
        return nullptr;
    }
    return &queue_.items[static_cast<size_t>(index_)];
}

void StudyController::Handle(Command command, int value) {
    switch (command) {
        case Command::kReloadQueue: {
            StudyQueue queue;
            std::string error;
            if (!StudyClient::GetInstance().FetchQueue(kQueueLimit, queue, error)) {
                {
                    std::lock_guard<std::mutex> guard(mutex_);
                    last_error_ = error;
                }
                ESP_LOGE(TAG, "queue failed: %s", error.c_str());
                ScheduleRetry();
                return;
            }
            CancelRetry();
            {
                std::lock_guard<std::mutex> guard(mutex_);
                queue_ = std::move(queue);
                index_ = queue_.items.empty() ? -1 : 0;
                showing_answer_ = false;
                last_loaded_index_ = -1;
                last_loaded_answer_ = false;
                last_etag_.clear();
                last_error_.clear();
            }
            ESP_LOGI(TAG, "queue loaded");
            LoadCurrentPage();
            break;
        }

        case Command::kNext:
        case Command::kPrev: {
            bool has_items = false;
            {
                std::lock_guard<std::mutex> guard(mutex_);
                if (!queue_.items.empty()) {
                    has_items = true;
                    const int count = static_cast<int>(queue_.items.size());
                    if (command == Command::kNext) {
                        index_ = (index_ + 1) % count;
                    } else {
                        index_ = (index_ - 1 + count) % count;
                    }
                    showing_answer_ = false;
                }
            }
            if (!has_items) {
                Handle(Command::kReloadQueue, 0);
                return;
            }
            LoadCurrentPage();
            break;
        }

        case Command::kToggleAnswer: {
            {
                std::lock_guard<std::mutex> guard(mutex_);
                showing_answer_ = !showing_answer_;
            }
            LoadCurrentPage();
            break;
        }

        case Command::kPlayAudio: {
            StudyItem item;
            {
                std::lock_guard<std::mutex> guard(mutex_);
                const StudyItem* current = CurrentItemLocked();
                if (current == nullptr) {
                    return;
                }
                item = *current;
            }
            const std::string url = StudyClient::GetInstance().AudioUrl(item.id, item.subject);
            ESP_LOGI(TAG, "dictation audio: %s", url.c_str());
            Application::GetInstance().PlayNotificationUrl(url);
            break;
        }

        case Command::kStartPomodoro: {
            int minutes = value;
            if (minutes < 1) {
                minutes = 1;
            }
            if (minutes > kPomodoroMaxMinutes) {
                minutes = kPomodoroMaxMinutes;
            }
            {
                std::lock_guard<std::mutex> guard(mutex_);
                pomodoro_remaining_s_ = minutes * 60;
                pomodoro_running_ = true;
            }
            if (pomodoro_timer_ != nullptr) {
                esp_timer_stop(pomodoro_timer_);
                esp_timer_start_periodic(pomodoro_timer_, kPomodoroTickUs);
            }
            if (sink_ != nullptr) {
                sink_->SetTimer(minutes * 60, true);
            }
            ESP_LOGI(TAG, "pomodoro started: %d minutes", minutes);
            break;
        }

        case Command::kStopPomodoro: {
            {
                std::lock_guard<std::mutex> guard(mutex_);
                pomodoro_running_ = false;
                pomodoro_remaining_s_ = 0;
            }
            if (pomodoro_timer_ != nullptr) {
                esp_timer_stop(pomodoro_timer_);
            }
            if (sink_ != nullptr) {
                sink_->SetTimer(-1, false);
            }
            ESP_LOGI(TAG, "pomodoro stopped");
            break;
        }

        case Command::kPomodoroTick: {
            int remaining = 0;
            {
                std::lock_guard<std::mutex> guard(mutex_);
                remaining = pomodoro_remaining_s_;
                if (remaining == 0) {
                    pomodoro_running_ = false;
                }
            }
            if (remaining == 0) {
                if (pomodoro_timer_ != nullptr) {
                    esp_timer_stop(pomodoro_timer_);
                }
                ESP_LOGI(TAG, "pomodoro finished");
            }
            if (sink_ != nullptr) {
                sink_->SetTimer(remaining, remaining > 0);
            }
            break;
        }

        case Command::kDictationStart: {
            std::string subject;
            std::string scope;
            {
                std::lock_guard<std::mutex> guard(mutex_);
                subject = pending_subject_;
                scope = pending_scope_;
            }
            if (subject != "chinese" && subject != "english") {
                ESP_LOGW(TAG, "dictation: unsupported subject '%s'", subject.c_str());
                if (sink_ != nullptr) {
                    sink_->ShowStatus("bad subject");
                }
                return;
            }

            std::vector<DictationItem> items;
            std::string error;
            if (!StudyClient::GetInstance().FetchDictation(subject, scope, kDictationMaxItems, items,
                                                           error)) {
                ESP_LOGE(TAG, "dictation fetch failed: %s", error.c_str());
                if (sink_ != nullptr) {
                    sink_->ShowStatus("no words");
                }
                return;
            }
            ESP_LOGI(TAG, "dictation start: %s/%s, %u words", subject.c_str(), scope.c_str(),
                     static_cast<unsigned>(items.size()));
            {
                std::lock_guard<std::mutex> guard(mutex_);
                dictation_ = std::move(items);
                dictation_index_ = 0;
                dictation_subject_ = subject;
            }
            // Dictation owns the speaker from now on: the model keeps answering in
            // the background but its TTS is dropped, and no tool except the
            // dictation controls may run.
            Application::GetInstance().SetAssistantAudioMuted(true);
            Application::GetInstance().SetToolsRestricted(true);
            PlayDictationItemLocked();
            break;
        }

        case Command::kDictationNext: {
            bool finished = false;
            {
                std::lock_guard<std::mutex> guard(mutex_);
                if (dictation_.empty()) {
                    return;
                }
                if (dictation_index_ + 1 >= dictation_.size()) {
                    finished = true;
                } else {
                    dictation_index_++;
                }
            }
            if (finished) {
                {
                    std::lock_guard<std::mutex> guard(mutex_);
                    dictation_.clear();
                    dictation_index_ = 0;
                }
                Application::GetInstance().SetAssistantAudioMuted(false);
                Application::GetInstance().SetToolsRestricted(false);
                if (sink_ != nullptr) {
                    sink_->ShowStatus("dictation done");
                }
                ESP_LOGI(TAG, "dictation finished");
            } else {
                PlayDictationItemLocked();
            }
            break;
        }

        case Command::kDictationRepeat: {
            PlayDictationItemLocked();
            break;
        }

        case Command::kDictationPrev: {
            {
                std::lock_guard<std::mutex> guard(mutex_);
                if (dictation_.empty()) {
                    return;
                }
                if (dictation_index_ > 0) {
                    dictation_index_--;
                }
            }
            PlayDictationItemLocked();
            break;
        }

        case Command::kDictationStop: {
            {
                std::lock_guard<std::mutex> guard(mutex_);
                dictation_.clear();
                dictation_index_ = 0;
            }
            Application::GetInstance().SetAssistantAudioMuted(false);
            Application::GetInstance().SetToolsRestricted(false);
            if (sink_ != nullptr) {
                sink_->ShowStatus("dictation stopped");
            }
            ESP_LOGI(TAG, "dictation stopped");
            break;
        }
    }
}

bool StudyController::PlayOggDirect(const std::string& url) {
    auto& app = Application::GetInstance();
    auto& audio = app.GetAudioService();

    // Let the assistant finish the sentence it is already speaking: mixing the
    // word into the TTS stream is worse than a short delay.
    for (int i = 0; i < 100 && !audio.IsPlaybackIdle(); ++i) {
        vTaskDelay(pdMS_TO_TICKS(100));
    }

    auto codec = Board::GetInstance().GetAudioCodec();
    if (codec != nullptr) {
        // The state machine disables the speaker when a turn ends, but the word
        // still has to come out, so force the output on for the playback.
        codec->EnableOutput(true);
    }

    auto http = Board::GetInstance().GetNetwork()->CreateHttp(0);
    if (!http) {
        ESP_LOGE(TAG, "dictation: cannot create http client");
        return false;
    }
    http->SetTimeout(8000);

    auto opened = http->Open("GET", url);
    if (!opened) {
        ESP_LOGE(TAG, "dictation: open failed: %s", opened.error().ToString().c_str());
        http->Close();
        return false;
    }
    auto status = http->GetStatusCode();
    if (!status || *status < 200 || *status >= 300) {
        ESP_LOGE(TAG, "dictation: http status %d", status ? *status : -1);
        http->Close();
        return false;
    }

    audio.ResetDecoder();

    size_t pushed = 0;
    auto demuxer = std::make_unique<OggDemuxer>();
    demuxer->OnPacket([&audio, &pushed](const uint8_t* data, int sample_rate,
                                        int frame_duration_ms, size_t size) {
        auto packet = std::make_unique<AudioStreamPacket>();
        packet->sample_rate = sample_rate;
        packet->frame_duration = frame_duration_ms;
        packet->payload.assign(data, data + size);
        if (audio.PushPacketToDecodeQueue(std::move(packet), true)) {
            pushed++;
        }
    });

    std::array<char, 1024> buffer;
    while (true) {
        auto read = http->Read(buffer.data(), buffer.size());
        if (!read) {
            ESP_LOGE(TAG, "dictation: read failed: %s", read.error().ToString().c_str());
            break;
        }
        if (*read == 0) {
            if (!demuxer->Finish()) {
                ESP_LOGW(TAG, "dictation: ogg stream ended early");
            }
            break;
        }
        demuxer->Process(reinterpret_cast<const uint8_t*>(buffer.data()), *read);
        if (demuxer->HasError()) {
            ESP_LOGE(TAG, "dictation: ogg demux error");
            break;
        }
    }
    http->Close();

    // Keep the speaker enabled until the queued packets have been played out.
    for (int i = 0; i < 200 && !audio.IsPlaybackIdle(); ++i) {
        vTaskDelay(pdMS_TO_TICKS(50));
    }

    ESP_LOGI(TAG, "dictation: pushed %u packets (%s)", static_cast<unsigned>(pushed),
             url.c_str());
    return pushed > 0;
}

void StudyController::PlayDictationItemLocked() {
    std::string url;
    std::string subject;
    std::string prompt;
    size_t position = 0;
    size_t total = 0;
    {
        std::lock_guard<std::mutex> guard(mutex_);
        if (dictation_.empty() || dictation_index_ >= dictation_.size()) {
            return;
        }
        const DictationItem& item = dictation_[dictation_index_];
        subject = item.subject.empty() ? dictation_subject_ : item.subject;
        url = StudyClient::GetInstance().DictationAudioUrl(subject, item.item_id);
        prompt = item.prompt;
        position = dictation_index_ + 1;
        total = dictation_.size();
    }

    ESP_LOGI(TAG, "dictation %u/%u prompt=%s", static_cast<unsigned>(position),
             static_cast<unsigned>(total), prompt.c_str());
    PlayOggDirect(url);

    if (sink_ != nullptr) {
        char status[32];
        snprintf(status, sizeof(status), "%s %u/%u", subject == "chinese" ? "CN" : "EN",
                 static_cast<unsigned>(position), static_cast<unsigned>(total));
        sink_->ShowStatus(status);
    }
}

void StudyController::LoadCurrentPage() {
    StudyItem item;
    bool same_page = false;
    std::string etag;
    std::string mode;
    int position = 0;
    int total = 0;
    {
        std::lock_guard<std::mutex> guard(mutex_);
        const StudyItem* current = CurrentItemLocked();
        if (current == nullptr) {
            return;
        }
        item = *current;
        mode = showing_answer_ ? "answer" : "question";
        same_page = (last_loaded_index_ == index_ && last_loaded_answer_ == showing_answer_);
        etag = same_page ? last_etag_ : item.etag;
        position = index_ + 1;
        total = static_cast<int>(queue_.items.size());
    }

    std::string error;
    std::string response_etag;
    int result = StudyClient::GetInstance().FetchPage(item.UrlFor(mode), etag, frame_,
                                                      response_etag, error);

    // A 304 only helps when the frame on the panel is still the same page.
    if (result == 0 && !same_page) {
        result = StudyClient::GetInstance().FetchPage(item.UrlFor(mode), "", frame_,
                                                      response_etag, error);
    }

    if (result < 0) {
        {
            std::lock_guard<std::mutex> guard(mutex_);
            last_error_ = error;
            last_loaded_index_ = -1;
        }
        ESP_LOGE(TAG, "page %s failed: %s", item.id.c_str(), error.c_str());
        if (sink_ != nullptr) {
            sink_->ShowStatus("net error");
        }
        return;
    }

    {
        std::lock_guard<std::mutex> guard(mutex_);
        last_loaded_index_ = index_;
        last_loaded_answer_ = showing_answer_;
        // Prefer the ETag the backend just sent; the queue does not carry one.
        last_etag_ = response_etag.empty() ? item.etag : response_etag;
        last_error_.clear();
    }

    if (sink_ != nullptr) {
        sink_->ShowPage(frame_);
        char status[24];
        snprintf(status, sizeof(status), "%d/%d %s", position, total,
                 mode == "answer" ? "A" : "Q");
        sink_->ShowStatus(status);
    }
    ESP_LOGI(TAG, "page shown: item %s (%s) %d/%d", item.id.c_str(), mode.c_str(), position,
             total);
}

std::string StudyController::DescribeStatus() {
    std::lock_guard<std::mutex> guard(mutex_);

    std::string text;
    if (queue_.items.empty()) {
        text = "学习内容还没有加载";
    } else {
        text = "当前第 " + std::to_string(index_ + 1) + "/" +
               std::to_string(queue_.items.size()) + " 项";
        const StudyItem* item = CurrentItemLocked();
        if (item != nullptr) {
            if (!item->subject.empty()) {
                text += "，学科：" + item->subject;
            }
            if (!item->title.empty()) {
                text += "，内容：" + item->title;
            }
        }
        text += showing_answer_ ? "，正在显示答案" : "，正在显示题目";
    }

    if (pomodoro_running_) {
        char buffer[48];
        snprintf(buffer, sizeof(buffer), "，番茄钟剩余 %d 分 %d 秒",
                 pomodoro_remaining_s_ / 60, pomodoro_remaining_s_ % 60);
        text += buffer;
    }

    if (!last_error_.empty()) {
        text += "（最近一次错误：" + last_error_ + "）";
    }
    return text;
}
