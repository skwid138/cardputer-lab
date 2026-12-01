# Firmware compatibility: Cardputer ADV + Cap LoRa-1262

Snapshot date: **2026-11-30**. Versions and activity change quickly, so re-verify before installing anything. Desk research only: nothing listed here has been installed on the lab device yet. "Works on ADV" means source or binary evidence of ADV support, not a hardware test.

Labels: **[V]** verified in upstream source, release asset or official docs · **[S]** community report · **[I]** inference · **[HW]** needs hardware validation · **[?]** unresolved.

## Rules that apply to everything below

1. **A full or merged image flashed at 0x0 wipes NVS** (BLE bonds, Wi-Fi credentials, app settings). Most images also replace the partition table, which orphans the old data partition. Classify a binary before using it: an `AA 50` partition-table magic at offset 0x8000 means it is a merged image [V].
2. **Format on mount failure.** MeshCore, Meshtastic, Bruce, Bit Pirate and Marauder reformat their data partition if it does not mount with *their* filesystem [V].
   - Under M5Launcher, firmwares share one data partition labelled `spiffs`, so a SPIFFS firmware (MeshCore) and a LittleFS firmware (Bruce, Meshtastic) can wipe each other [I from V code; HW].
   - **Treat every firmware swap as identity-destroying unless the identity is backed up and the restore path has been tested.** See the [backup runbook](../guides/meshcore-identity-backup.md).
3. **ADV keyboard.** Builds made before M5Cardputer 1.1.0, or with their own GPIO-matrix keyboard code, leave only Enter/G0 working on the ADV. A quick check is `grep -a TCA8418 <bin>` [V].
4. **Cap RF switch.** The Cap's antenna path is powered only after firmware sets IO-expander 0x43 pin P0 [V]. Firmware that skips this cannot use the antenna properly. That includes Bruce and possibly UIFlow2's Cap library.
5. **LoRa defaults are mostly EU.** The factory demo uses a fixed 868.0 MHz; UIFlow2 examples use 868 MHz; roro9stack has EU868 only; Bruce defaults to 434.5 MHz. **Confirm US 902–928 MHz settings before any transmission** [V].
6. **M5Burner and LauncherHub are discovery sources, not trust anchors.** They carry third-party re-uploads, stale versions, and the same version label with different bytes, and publish no checksums [V]. Pin GitHub release assets by SHA-256.
7. **No PSRAM.** Memory-heavy features regress on the ADV, for example Bruce 1.17 Wi-Fi/BLE (#3090, #3108) [V].

## Mesh, LoRa and GNSS

| Project | Version (date) | License | ADV | Cap LoRa | Cap GNSS | US region | Install | Data / persistence | Notes |
|---|---|---|---|---|---|---|---|---|---|
| **zbruceli/meshcore_cardputer** ("Bruce's MeshCore"), *currently installed* | v0.5.0 (2026-11-25) | MIT | Yes, ADV-only [V] | Yes (P0, DIO2, TCXO 1.8 V) [V] | Yes, plus a wardrive CSV logger [V] | USA preset 910.525 MHz / 62.5 kHz / SF7 [V] | Merged @0x0 (`default_8MB`) | SPIFFS `0x670000/0x180000`: identity, contacts, channels, messages. **No key export** [V] | Upstream MeshCore 1.18.0 engine plus a keyboard UI and BLE companion. GPIO46 fix pending (PR #3) |
| MeshCore (official) | companion-v1.18.0 (2026-10-15) | MIT | **No target** [V] | — | — | USA preset | — | — | Feature request #2458 closed "not planned". Community PR #2496 open, unreviewed |
| arthubhub/meshcore-cardputer | v1.0.0 (2026-11-22) | **none** | Yes [V] | Yes [V] | Yes [V] | Yes [V] | Merged; Launcher-oriented layouts | LittleFS. **On-device SD backup including the private key** [V] | No license, so its code cannot be reused |
| MultiMote/meshcore-cardputer-adv | 2026.10.1 (2026-10-18) | MIT | Yes | Yes | Yes (CASIC standby) | Configurable [I] | Custom flasher / esptool | **Entire MeshCore data store, including the identity, on SD** [V] | Development "paused" |
| Stachugit/MeshCore-Cardputer-ADV | v1.10 (2026-01-27) | MIT | Yes | Yes | Yes | Unclear [?] | Web flasher | SPIFFS | Dormant; GPIO46/Cap init fix unmerged. Avoid |
| **Meshtastic** (official) | 2.7.26 stable (2026-06-24); 2.8.x alpha | GPL-3.0 | Yes, `m5stack-cardputer-adv` [V] | Yes [V] | Yes [V] | Yes: LongFast 906.875 MHz / 250 kHz; 2.8 BaseUI → 500 kHz LongTurbo [V] | Web flasher (tier 1), esptool | LittleFS on `spiffs` @0x670000. SD backup only on an unreleased branch [V] | Best-supported radio firmware. **Not interoperable with MeshCore** (different sync word/protocol) [V] |
| Meshtastic ADV (fork) | v1.1.2 (2026-10-09) | GPL-3.0 | Yes [V] | Yes [V] | Yes [I] | Yes [I] | Web flasher, Launcher catalog, esptool | Flash plus **automatic SD profile including keys** [V] | Keyboard chat UI on the 2.7.26 core |
| Ratspeak handheld (Reticulum) | 2.3.5 (2026-11-08) | Reticulum License (non-OSI) | Yes [V] | Yes [V] | GPS time [V] | 915.000 MHz [V] | Web flasher, Launcher bin | Flash, optional SD | Standalone LXMF plus RNode mode for Sideband |
| roro9stack | v0.36.0 (2026-11-25) | GPL-3.0 | ADV-only [V] | MeshCore messenger [V] | Yes [V] | **EU868 only** [V] | factory.bin, signed OTA | SD, NVS, spiffs | Strong engineering practice; US TX missing |
| Cardputer GPS Info | v1.2.1 (2026-11-04) | Apache-2.0 | Yes [V] | n/a | Yes [V] | n/a | Launcher bin | SD config | Receive-only GNSS viewer |
| GPS Logger / NMEA server (cdaller) | v1.11.6 (2026-11-05) | Apache-2.0 | Yes [V] | n/a | Yes [I] | n/a | Release bin | SD CSV/GPX | GNSS logging plus Wi-Fi NMEA server |
| RNode firmware (upstream/CE) | 1.86 / 1.75 | GPL-3.0 | **No board** [V] | — | — | — | — | — | Port possible (T-Deck precedent); low priority |
| LoRa APRS (CA2RXU) | V4.0.2 | GPL-3.0 | No variant [V] | — | — | — | — | — | Impractical in the US on this hardware [I] |

## General-purpose and hardware-hacking

| Project | Version (date) | License | ADV | Cap | Install | Data / persistence | Notes |
|---|---|---|---|---|---|---|---|
| **ESP32 Bit Pirate** | v1.8 (2026-10-11) | MIT | Yes, separate `cardputer-adv` build [V] | Pin map yes; **RF-switch support only on `main` (after v1.8)** [V] | Merged (~4.1 MB) | LittleFS (formats on mount failure), NVS Wi-Fi | Best hardware-hacking tool: UART/I2C/SPI/1-Wire/JTAG scan/SUMP logic analyser. **No standalone UART→SD logging** |
| **Bruce** | 1.17 (2026-11-12) | AGPL-3.0 | Yes, runtime detection [V] | **No** (no RF-switch/BUSY handling) [V]; GNSS yes | Merged (~4.6 MB), web flasher, Launcher | LittleFS 3 MB on `spiffs` (formats on mount failure); SD config | **1.17 has ADV memory regressions** (#3090, #3108); pin 1.16.1 or a fixed 1.17.x. Includes Wi-Fi/BLE/RF attack features (authorized targets only) |
| ESP32 Marauder | v1.21.0 (2026-11-20) | MIT | Yes, `MARAUDER_CARDPUTER_ADV` [V] | GNSS only | App-only (1.74 MB) | SPIFFS (formats on mount failure), SD | Open ADV black-screen report #1655 [S]. M5Burner entry is a 2024 fork |
| NEMO | v3.2.2 (2026-07-15) | GPL-2/3 | Yes [V] | — | Merged | NVS, SD | Low activity |
| BreezyBox | v1.4.1 (2026-10-01) | MIT | Yes, runtime detection [V] | — | Merged (Launcher-compatible layout) | LittleFS, SD | Shell, SSH client with known-hosts, vi, Lua |
| PocketWUI | v2.2.0 (2026-10-05) | MIT | Yes [V] | — | Launcher app bin + full bin | SD | Browser/WebDAV SD manager. SD sync without removing the card |
| NVS Manager | v1.0.0 (2026-09-18) | MIT | Yes [S] | — | Launcher app bin; full bin named `-ERASES-NVS` | Reads/writes NVS; SD backups with SHA-256 | Useful to inspect and back up NVS before experiments |
| Ultimate Remote | v1.3 (2026-10-18) | MIT | Yes [V] | — | Merged | SD (Flipper `.ir`) | IR TX only (the ADV has no IR receiver) |
| M5 Cardputer-Adv UserDemo (factory) | ADV-V0.3 | MIT | Yes [V] | Partial; **LoRa chat fixed at 868.0 MHz** [V] | Merged | NVS | Known-good baseline and reference drivers. Do not transmit in the US |
| M5Apps | v2.7 (2026-11-15) | MIT | Yes [V] | — | Merged; its own multi-app installer | `apps_nvs`, SD | Alternative to Launcher; repartitions flash |
| EMBER (audio) | v2.0 (2026-09-29) | MIT | ADV-only [V] | — | App bin | SD | Music player |
| MicroCOM (UART terminal) | v1.1 (2025-01-14) | MIT | **GitHub bin: no**; M5Burner bin: yes (different bytes) [V] | — | Merged | — | Stale; no logging |
| Legacy original-only bins (I2C-Scanner, Esp32-USB-Stick, old SSH clients) | 2023–2024 | MIT | **No** [V] | — | Merged (some full 8 MB) | — | Avoid on ADV unless rebuilt |

## Scripting platforms

| Platform | Version | ADV support | Notes |
|---|---|---|---|
| UIFlow2 (M5Stack) | 2.5.5 (2026-11-18) | Full, separate ADV image [V] | Richest hardware libraries, including Cap LoRa/GNSS classes. **Open security issue #130:** the web REPL makes an unauthenticated connection to M5's cloud and feeds remote input into the REPL. Keep it off trusted networks. The full image overwrites NVS |
| MicroHydra | v2.6-preview | Partial: keyboard and IMU yes, **no ES8311 audio** (#203), SD mount issue (#212) [V] | GPL-3.0 community app host. Upstream contribution candidate |
| Picoware | v2.6.0 (2026-11-04) | ADV-only [V] | GPL-3.0 MicroPython "OS"; fast-moving, single developer |
| Plain MicroPython | v1.29.0 | No Cardputer board; generic S3 build plus your own drivers [V] | Most control; drivers are DIY |
| CircuitPython | 11.0.0-beta.0 | No ADV board definition [V] | Upstream gap |

## Upstream contribution candidates (none filed; owner approval required)

| Project | Opportunity | Status |
|---|---|---|
| zbruceli/meshcore_cardputer | Identity backup/restore (SD export of engine files with warnings), or enabling upstream's default key export/import flags; full public-key display | No existing issue. Highest value for this lab |
| Bruce | Cap LoRa-1262 support: BUSY pin, RF-switch enable via 0x43 P0, in-band default frequency | #2872 closed as stale; no PR |
| ESP32 Bit Pirate | Standalone timestamped UART→SD logging | Gap confirmed; #71 related |
| MicroHydra | ES8311 audio on ADV (#203, help wanted); SD mount (#212) | Open; check for fresh PRs first |
| Meshtastic | Forward-port SD prefs backup (#10884) to `develop`; keyboard lock (#10550) | No duplicate found |
| Meshtastic / MeshCore ports | TCXO voltage evidence (1.8 V vs 3.0 V) | Needs hardware measurement first |
| M5Launcher | Per-app data partition isolation, warnings on filesystem-type change, SHA-256 in catalog manifests | Not found as issues |

## Upstream links (accessed 2026-11-30)

- MeshCore ports: https://github.com/zbruceli/meshcore_cardputer · https://github.com/meshcore-dev/MeshCore · https://github.com/arthubhub/meshcore-cardputer · https://github.com/MultiMote/meshcore-cardputer-adv · https://github.com/Stachugit/MeshCore-Cardputer-ADV
- Meshtastic: https://github.com/meshtastic/firmware (`variants/esp32s3/m5stack_cardputer_adv`) · https://github.com/anton-vinogradov/meshtastic-adv
- Reticulum / other radio: https://github.com/ratspeak/ratspeak-handheld · https://git.twis.la/twisla/roro9stack · https://github.com/markqvist/RNode_Firmware · https://github.com/richonguzman/LoRa_APRS_Tracker
- GNSS: https://github.com/alcor55/Cardputer-GPS-Info · https://github.com/cdaller/cardputer-gps-logger-nmea-server
- General: https://github.com/geo-tp/ESP32-Bit-Pirate · https://github.com/BruceDevices/firmware · https://github.com/justcallmekoko/ESP32Marauder · https://github.com/n0xa/m5stick-nemo · https://github.com/chrisdiana/breezybox-cardputer · https://github.com/AFetisa/pocket-wui · https://github.com/FoxKyong/nvs-manager · https://github.com/geo-tp/Ultimate-Remote · https://github.com/m5stack/M5Cardputer-UserDemo (branch `CardputerADV`) · https://github.com/d4rkmen/M5Apps · https://github.com/HorseyofCoursey/EMBER · https://github.com/geo-tp/MicroCOM
- Scripting: https://github.com/m5stack/uiflow-micropython · https://github.com/echo-lalia/MicroHydra · https://github.com/jblanked/Picoware · https://github.com/adafruit/circuitpython
- Launcher: https://github.com/bmorcelli/Launcher

Detailed notes, asset hashes and per-claim sources are kept locally in `.project-plans/research/2026-11-30_radio-mesh-gnss-ecosystem.md` and `2026-11-30_general-firmware-ecosystem.md`.
