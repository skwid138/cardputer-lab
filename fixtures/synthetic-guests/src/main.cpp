// Synthetic guest fixture firmware for the M5Stack Cardputer ADV.
//
// One source, two apps (fixture-a, fixture-b): the app id, seed and accent colour come from build
// flags. All state is a LittleFS volume on the partition labelled "spiffs" (the managed guest data
// partition, mounted by label exactly as Bit Pirate does). No NVS, no radio, no networking, no
// OTA, no flash access outside the LittleFS driver. The fixture logic is in core/fixture_core.*,
// which the host tests exercise.
#include "fixture_core.h"

#include <LittleFS.h>
#include <M5Cardputer.h>

#ifndef FIXTURE_APP_ID
#error "FIXTURE_APP_ID (the lifecycle app id) must be defined by the build environment"
#endif
#ifndef FIXTURE_SEED
#error "FIXTURE_SEED must be defined by the build environment"
#endif
#ifndef FIXTURE_COLOR
#define FIXTURE_COLOR 0x07FF
#endif

namespace {

constexpr const char *kLabel = "spiffs"; // the partition label, not a filesystem type
constexpr uint32_t kPartitionSize = 0x70000;
const fx::Identity kId{FIXTURE_APP_ID, FIXTURE_SEED};

// ---- fx::Storage over the Arduino LittleFS ----
class LfsWriter : public fx::Writer {
public:
    explicit LfsWriter(File f) : f_(f) {}
    bool write(const uint8_t *d, size_t n) override { return f_ && f_.write(d, n) == n; }
    bool close() override {
        bool ok = bool(f_);
        if (f_) f_.close();
        return ok;
    }

private:
    File f_;
};

class LfsStorage : public fx::Storage {
public:
    std::unique_ptr<fx::Writer> create(const char *path) override {
        std::string p(path);
        for (size_t i = 1; (i = p.find('/', i)) != std::string::npos; ++i) LittleFS.mkdir(p.substr(0, i).c_str());
        return std::unique_ptr<fx::Writer>(new LfsWriter(LittleFS.open(path, FILE_WRITE)));
    }
    bool read(const char *path, const std::function<void(const uint8_t *, size_t)> &sink) override {
        File f = LittleFS.open(path, FILE_READ);
        if (!f || f.isDirectory()) return false;
        uint8_t buf[512];
        for (;;) {
            size_t n = f.read(buf, sizeof buf);
            if (n == 0) break;
            sink(buf, n);
        }
        return true;
    }
    bool exists(const char *path) override { return LittleFS.exists(path); }
    bool list(const char *dir, std::vector<Entry> &out) override {
        out.clear();
        File d = LittleFS.open(dir);
        if (!d) return true; // no directory: nothing in it
        if (!d.isDirectory()) return false;
        const std::string base = std::string(dir) == "/" ? "" : std::string(dir);
        for (File f = d.openNextFile(); f; f = d.openNextFile()) {
            std::string name = f.name(); // the entry's own name, without its directory
            name = name.substr(name.rfind('/') == std::string::npos ? 0 : name.rfind('/') + 1);
            out.push_back({base + "/" + name, f.isDirectory()});
        }
        return true;
    }
    bool remove(const char *path) override { return LittleFS.remove(path); }
};

LfsStorage storage;
bool mounted = false;
fx::Report last;
uint32_t boots = 0;
char armed = 0; // a pending destructive command: '1'..'4' provision a profile, 'f' format
std::string notice;

bool mount(bool format) { return mounted = LittleFS.begin(format, "/lfs", 10, kLabel); }

void draw() {
    auto &d = M5Cardputer.Display;
    d.fillScreen(TFT_BLACK);
    d.setTextColor(FIXTURE_COLOR);
    d.setTextSize(2);
    d.setCursor(4, 4);
    d.print(kId.appId);
    d.setTextSize(1);
    d.setTextColor(TFT_WHITE);
    d.setCursor(4, 30);
    if (!mounted) {
        d.setTextColor(TFT_RED);
        d.print("MOUNT FAILED (label spiffs)");
    } else {
        d.printf("boots %lu   used %u/%u KB", (unsigned long)boots, (unsigned)(LittleFS.usedBytes() / 1024),
                 (unsigned)(LittleFS.totalBytes() / 1024));
    }
    d.setTextSize(3);
    d.setCursor(4, 46);
    d.setTextColor(last.pass ? TFT_GREEN : TFT_RED);
    d.print(last.pass ? "PASS" : "FAIL");
    d.setTextSize(1);
    d.setTextColor(TFT_WHITE);
    d.setCursor(4, 78);
    d.print(fx::reportLine(last).c_str());
    d.setCursor(4, 100); // the report line above may wrap onto a second row
    d.print(notice.c_str());
    d.setCursor(4, 116);
    d.setTextColor(TFT_YELLOW);
    d.print(armed ? "Enter = confirm, other = cancel" : "v verify 1-4 profile n note f fmt");
}

void verifyNow() {
    last = mounted ? fx::verify(storage, kId, kPartitionSize) : fx::notMounted();
    if (mounted) boots = last.counter;
    Serial.printf("app=%s %s\n", kId.appId, fx::reportLine(last).c_str());
    if (mounted) Serial.printf("app=%s state=%s content=%s counter=%lu note=%lu\n", kId.appId, last.stateId.c_str(), last.contentId.c_str(), (unsigned long)last.counter, (unsigned long)last.noteBytes);
    if (!last.detail.empty()) Serial.print(last.detail.c_str());
}

void handle(char c) {
    notice.clear();
    if (armed) {
        char a = armed;
        armed = 0;
        if (c != '\n' && c != '\r' && c != 'y') { notice = "cancelled"; return; }
        if (a == 'f') {
            bool ok = mounted ? LittleFS.format() : mount(true);
            mounted = ok && (mounted || LittleFS.begin(false, "/lfs", 10, kLabel));
            boots = 0;
            notice = ok ? "formatted (not provisioned)" : "format failed";
        } else if (!mounted) {
            notice = "not mounted: format first (f)";
        } else {
            fx::Profile p = fx::Profile(a - '1');
            notice = fx::provision(storage, kId, p, kPartitionSize) ? "provisioned" : "provision FAILED";
            boots = 0;
        }
        verifyNow();
        return;
    }
    switch (c) {
        case 'v': verifyNow(); break;
        case '1': case '2': case '3': case '4':
            armed = c;
            notice = std::string("provision ") + fx::profileName(fx::Profile(c - '1')) + "? erases";
            break;
        case 'f': armed = 'f'; notice = "format the volume?"; break;
        case 'n':
            if (mounted) {
                fx::appendNote(storage, ("note at boot " + std::to_string(boots)).c_str());
                notice = "note appended";
                verifyNow();
            }
            break;
        default: break;
    }
}

} // namespace

void setup() {
    auto cfg = M5.config();
    M5Cardputer.begin(cfg, true);
    M5Cardputer.Display.setRotation(1);
    Serial.begin(115200);
    mount(false); // never formats by itself: a lost or wrong state must stay visible
    if (mounted) boots = fx::bumpBootCounter(storage);
    Serial.printf("app=%s seed=0x%016llx mounted=%d boots=%lu\n", kId.appId, (unsigned long long)kId.seed, mounted,
                  (unsigned long)boots);
    verifyNow();
    draw();
}

void loop() {
    M5Cardputer.update();
    bool dirty = false;
    if (M5Cardputer.Keyboard.isChange() && M5Cardputer.Keyboard.isPressed()) {
        auto st = M5Cardputer.Keyboard.keysState();
        if (st.enter) handle('\n');
        for (char c : st.word) handle(c);
        dirty = true;
    }
    while (Serial.available()) {
        handle(char(Serial.read()));
        dirty = true;
    }
    if (dirty) draw();
    delay(20);
}
