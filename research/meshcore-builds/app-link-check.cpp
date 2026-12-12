// app-link-check.cpp: the host half of app-link-check.sh. It runs the phone app's link exactly as a
// meshcore_cardputer tree's src/main.cpp composes it, with that tree's own radio gate (companion_gate.cpp, fork
// PR #4) and app-send tap (sent_msgs.cpp, fork PR #5). The script copies the RadioGateSerial class, the gate and tap
// declarations and appSent() verbatim from main.cpp into app-link-extract.inc; only their surroundings are fakes:
// the app's Bluetooth link (interface_manager), the radio state, the chat client and the engine.
//
// Checked: without a radio, a text send never reaches the engine or the chat client and the app gets the protocol's
// refusal; a local command still reaches the engine; with the radio, each accepted send reaches the chat client once.
#include <stdio.h>
#include <string.h>
#include "companion_gate.h"
#include "sent_msgs.h"

static int fails = 0;
#define CHECK(c) \
  do { \
    if (!(c)) { \
      printf("FAIL line %d: %s\n", __LINE__, #c); \
      fails++; \
    } \
  } while (0)

// msg_log.h, which sent_msgs.cpp links against. Nothing here logs: the chat client below is a fake.
uint32_t msg_seq = 0, msg_added = 0;
static Msg msgs[MSG_LOG_SIZE];
static int msg_count = 0;
int msgCount() { return msg_count; }
Msg* msgAt(int i) { return &msgs[i]; }
Msg* msgAdd() {
  if (msg_count == MSG_LOG_SIZE) msg_count = 0;
  memset(&msgs[msg_count], 0, sizeof(Msg));
  msg_added++;
  return &msgs[msg_count++];
}
void msgsChanged() { }

// MeshCore's BaseSerialInterface at the pinned commit (src/helpers/BaseSerialInterface.h, 81dbae5): the same
// virtuals, without its Arduino.h include.
class BaseSerialInterface {
protected:
  BaseSerialInterface() { }

public:
  virtual ~BaseSerialInterface() { }
  virtual void enable() = 0;
  virtual void disable() = 0;
  virtual bool isEnabled() const = 0;
  virtual bool isConnected() const = 0;
  virtual void loop() { }
  virtual bool isWriteBusy() const = 0;
  virtual size_t writeFrame(const uint8_t src[], size_t len) = 0;
  virtual size_t checkRecvFrame(uint8_t dest[]) = 0;
};

// The radio's state (radio_presence.h's radio_status, as main.cpp reads it).
struct FakeRadioStatus {
  bool is_ready = false;
  bool ready() const { return is_ready; }
};
static FakeRadioStatus radio_status;

// The chat client: counts what appSent() hands it.
struct FakeClient {
  int calls = 0;
  AppSend last = {};
  char text[APP_FRAME_MAX + 1] = "";
  void onAppSend(const AppSend& s) {
    calls++;
    last = s;
    memcpy(text, s.text, s.text_len);
    text[s.text_len] = 0;
  }
};
static FakeClient client;

// The app's side of the link (main.cpp's interface_manager).
struct Frame {
  uint8_t buf[APP_FRAME_MAX];
  size_t len;
};
class FakeApp : public BaseSerialInterface {
public:
  Frame in[8];
  int in_head = 0, in_n = 0;
  Frame out[16];
  int out_n = 0;
  bool enabled = false;
  void enable() override { enabled = true; }
  void disable() override { enabled = false; }
  bool isEnabled() const override { return enabled; }
  bool isConnected() const override { return true; }
  bool isWriteBusy() const override { return false; }
  size_t writeFrame(const uint8_t src[], size_t len) override {
    Frame& f = out[out_n++ % 16];
    memcpy(f.buf, src, len);
    f.len = len;
    return len;
  }
  size_t checkRecvFrame(uint8_t dest[]) override {
    if (in_head == in_n) return 0;
    const Frame& f = in[in_head++ % 8];
    memcpy(dest, f.buf, f.len);
    return f.len;
  }
  void send(const uint8_t* f, size_t len) {
    Frame& q = in[in_n++ % 8];
    memcpy(q.buf, f, len);
    q.len = len;
  }
  const Frame& last() const { return out[(out_n - 1) % 16]; }
};
static FakeApp interface_manager;

// From the tree's src/main.cpp, verbatim: RadioGateSerial, the gate, appSent() and app_link.
#include "app-link-extract.inc"

// The engine, on the link main.cpp starts it on (the script checks it is app_link): it reads one command, as
// MyMesh::checkSerialInterface does, and replies before reading another. A text send is accepted.
static int engine_seen = 0;
static void engineStep() {
  uint8_t frame[APP_FRAME_MAX + 1];
  size_t len = app_link.checkRecvFrame(frame);
  if (len == 0) return;
  engine_seen++;
  if (frame[0] == APP_CMD_SEND_DM) {
    uint8_t sent[APP_SENT_LEN] = {APP_RESP_SENT, 1, 0x11, 0x22, 0x33, 0x44, 0x88, 0x13, 0, 0};
    app_link.writeFrame(sent, sizeof(sent));
  } else {
    uint8_t ok[1] = {APP_RESP_OK};
    app_link.writeFrame(ok, 1);
  }
}

static size_t dmCommand(uint8_t* f, uint32_t ts, const char* text) {
  f[0] = APP_CMD_SEND_DM;
  f[1] = APP_TXT_PLAIN;
  f[2] = 0;   // attempt
  memcpy(&f[3], &ts, 4);
  memcpy(&f[7], "\x01\x02\x03\x04\x05\x06", APP_KEY_LEN);
  size_t n = strlen(text);
  memcpy(&f[APP_DM_TEXT], text, n);
  return APP_DM_TEXT + n;
}

static size_t channelCommand(uint8_t* f, uint32_t ts, const char* text) {
  f[0] = APP_CMD_SEND_CHAN;
  f[1] = APP_TXT_PLAIN;
  f[2] = 0;   // channel index
  memcpy(&f[3], &ts, 4);
  size_t n = strlen(text);
  memcpy(&f[APP_CHAN_TEXT], text, n);
  return APP_CHAN_TEXT + n;
}

static bool refusal(const Frame& f) { return f.len == 2 && f.buf[0] == 1 && f.buf[1] == 4; }   // ERR, BAD_STATE

int main() {
  uint8_t f[APP_FRAME_MAX];
  app_link.enable();
  CHECK(interface_manager.isEnabled());

  // No radio: both text sends are refused before the engine, and nothing reaches the chat client.
  radio_status.is_ready = false;
  interface_manager.send(f, dmCommand(f, 1800000000, "synthetic dm"));
  engineStep();
  CHECK(engine_seen == 0);
  CHECK(client.calls == 0);
  CHECK(interface_manager.out_n == 1 && refusal(interface_manager.last()));
  interface_manager.send(f, channelCommand(f, 1800000001, "synthetic channel"));
  engineStep();
  CHECK(engine_seen == 0);
  CHECK(client.calls == 0);
  CHECK(interface_manager.out_n == 2 && refusal(interface_manager.last()));

  // No radio: a local command (CMD_GET_CONTACTS) reaches the engine; its reply is not a send's.
  uint8_t get_contacts[1] = {4};
  interface_manager.send(get_contacts, 1);
  engineStep();
  CHECK(engine_seen == 1);
  CHECK(client.calls == 0);
  CHECK(interface_manager.out_n == 3 && !refusal(interface_manager.last()));

  // Radio ready: each accepted send reaches the chat client once, with its own fields.
  radio_status.is_ready = true;
  interface_manager.send(f, dmCommand(f, 1800000002, "synthetic dm 2"));
  engineStep();
  CHECK(engine_seen == 2);
  CHECK(client.calls == 1);
  CHECK(client.last.dm && client.last.sender_ts == 1800000002 && client.last.ack == 0x44332211);
  CHECK(strcmp(client.text, "synthetic dm 2") == 0);
  CHECK(interface_manager.last().buf[0] == APP_RESP_SENT);
  interface_manager.send(f, channelCommand(f, 1800000003, "synthetic channel 2"));
  engineStep();
  CHECK(engine_seen == 3);
  CHECK(client.calls == 2);
  CHECK(!client.last.dm && strcmp(client.text, "synthetic channel 2") == 0);

  // The radio gone again: refused, and nothing more is reported.
  radio_status.is_ready = false;
  interface_manager.send(f, channelCommand(f, 1800000004, "synthetic channel 3"));
  engineStep();
  CHECK(engine_seen == 3);
  CHECK(client.calls == 2);
  CHECK(refusal(interface_manager.last()));

  if (fails) {
    printf("%d check(s) failed\n", fails);
    return 1;
  }
  printf("all checks passed\n");
  return 0;
}
