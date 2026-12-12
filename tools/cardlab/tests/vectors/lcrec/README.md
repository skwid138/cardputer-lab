# lcrec vectors

`vectors.json` holds eight synthetic record-region dumps (the first 2048 bytes of each of the 8 ring sectors; an empty
string is an erased sector) with the verdict and fields the Launcher fork's own `RecordStore::load` gave them.

- Source: `skwid138/Launcher` `09a0674a84b82856859f44d492324f05f6150421`, `src/lifecycle/lc_record.cpp` and `lc_engine.cpp`
  (`layoutFingerprint`), driven by `gen_vectors.cpp` here on the fork's `test/host/lifecycle/fakes.h` `FakeFlash`.
- Generated 2026-12-12 with Apple clang, C++17, ArduinoJson 7.4.3 (only to link `lc_store.cpp`); reproduce with the
  command at the top of `gen_vectors.cpp`. Pure synthetic app names (`alpha`, `bravo`, `zulu`), no device data.
- Limitation: the vectors exercise the fork's encoder and loader on a fake; they say nothing about a device's flash.
