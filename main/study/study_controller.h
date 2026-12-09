#ifndef STUDY_CONTROLLER_H
#define STUDY_CONTROLLER_H

#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include <freertos/task.h>

#include <cstdint>
#include <mutex>
#include <string>
#include <vector>

#include "study_client.h"
#include "study_page_sink.h"

/**
 * Study session state: which item is on screen, whether the answer page is
 * shown, and the pomodoro timer.
 *
 * Every public method only enqueues a command, so callers on the main task, the
 * protocol task or an MCP handler never block on the network. A single worker
 * task owns the HTTP traffic and the panel refreshes.
 */
class StudyController {
public:
    static StudyController& GetInstance();

    // Called once from the board constructor, after the panel is initialized.
    void Initialize(StudyPageSink* sink);
    void RegisterMcpTools();

    void RequestQueueReload();
    void Next();
    void Prev();
    void ToggleAnswer();
    void PlayCurrentAudio();
    void StartPomodoro(int minutes);
    void StopPomodoro();

    // Dictation session (firmware side): fetch the queue, play each word's
    // pre-generated OGG, advance on command.
    void StartDictation(const std::string& subject, const std::string& scope);
    void NextDictation();
    void PrevDictation();
    void RepeatDictation();
    void StopDictation();

    // Human readable state for the MCP tools; never blocks on the network.
    std::string DescribeStatus();

private:
    enum class Command : uint8_t {
        kReloadQueue,
        kNext,
        kPrev,
        kToggleAnswer,
        kPlayAudio,
        kStartPomodoro,
        kStopPomodoro,
        kPomodoroTick,
        kDictationStart,
        kDictationNext,
        kDictationPrev,
        kDictationRepeat,
        kDictationStop,
    };

    struct CommandMessage {
        Command command = Command::kReloadQueue;
        int value = 0;
    };

    StudyController() = default;

    static void WorkerEntry(void* arg);
    static void PomodoroTickEntry(void* arg);
    static void RetryTimerEntry(void* arg);

    void WorkerLoop();
    void Handle(Command command, int value);
    void LoadCurrentPage();
    const StudyItem* CurrentItemLocked() const;
    void Enqueue(Command command, int value = 0);
    void ScheduleRetry();
    void CancelRetry();

    StudyPageSink* sink_ = nullptr;
    QueueHandle_t commands_ = nullptr;
    TaskHandle_t worker_ = nullptr;
    esp_timer_handle_t pomodoro_timer_ = nullptr;
    esp_timer_handle_t retry_timer_ = nullptr;
    bool partial_refresh_ = false;
    int retry_count_ = 0;

    std::mutex mutex_;
    StudyQueue queue_;
    int index_ = -1;
    bool showing_answer_ = false;
    int last_loaded_index_ = -1;
    bool last_loaded_answer_ = false;
    std::string last_etag_;
    std::string last_error_;

    uint8_t* frame_ = nullptr;

    int pomodoro_remaining_s_ = 0;
    bool pomodoro_running_ = false;

    // Dictation session state.
    std::vector<DictationItem> dictation_;
    size_t dictation_index_ = 0;
    std::string dictation_subject_;
    std::string pending_subject_;
    std::string pending_scope_;
    void PlayDictationItemLocked();

    // Plays an OGG/Opus URL straight into the decode queue. NotifyPlayer refuses
    // anything but the idle state, which never happens mid-conversation, so the
    // dictation words take this path instead.
    bool PlayOggDirect(const std::string& url);
};

#endif  // STUDY_CONTROLLER_H
