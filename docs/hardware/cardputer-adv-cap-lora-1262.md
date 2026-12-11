# Hardware reference: Cardputer ADV + Cap LoRa-1262

Status: **desk research** (2026-11-30), from official schematics, datasheets and pinned upstream source; see [Sources](#sources). A few items have since been **observed on the lab's device** during the migration work (2026-12-02 to 2026-12-10): see [Observed on the lab's device](#observed-on-the-labs-device). Everything else still needs physical validation.

Labels: **[V]** verified against a cited primary source · **[V device]** observed on the lab's device (read-only flash reads, or the owner's observations where stated; the evidence is private, and #5 and #51 summarize it) · **[S]** secondary/community · **[I]** inference · **[HW]** needs physical validation · **[?]** unresolved/conflicting.

## At a glance

| Item | Finding | |
|---|---|---|
| Kit | Cardputer Mesh Kit (K152) = Cardputer-Adv (K132-Adv) + Cap LoRa-1262 (U214) + RP-SMA antenna | [V] [1][5] |
| Module / SoC | Stamp-S3A, ESP32-S3FN8, dual LX7 @ 240 MHz | [V] [1][4] |
| Flash / PSRAM | 8 MB in-package flash, **no PSRAM** | [V] [13] |
| Display | ST7789V2, 1.14", 240×135, own SPI pins (G33–G38) | [V] [1] |
| Keyboard | **TCA8418 I²C controller** at 0x34, INT on G11 (the original Cardputer used a GPIO matrix) | [V] [3] |
| Audio | ES8311 codec at 0x18 + NS4150B amp; analog MEMS mic via the codec | [V] [3] |
| IMU | BMI270 at 0x69 | [V] [3] |
| USB | Native USB-Serial/JTAG (G19/G20); appears as `/dev/cu.usbmodem*` on macOS | [V] [4] |
| Battery | **1500 mAh** per current spec (changed from 1750 mAh on 2026-07-13; your unit's capacity is unknown) | [V] [1] [HW] |
| Charging | TP4057 linear charger; **charge status and battery current are not readable** | [V] [3][17] |
| Battery level | Only VBAT/2 on G10 (ADC). Firmware percentages are crude linear maps of voltage | [V] [21] |
| microSD | SPI, CS G12, **shares SCK/MOSI/MISO with the LoRa radio**; no card-detect | [V] [3][6] |
| Grove (HY2.0-4P) | G1 (SCL) / G2 (SDA), 10 kΩ pull-ups to 3.3 V, **5 V on pin 3** (source selectable, see below) | [V] [3] |
| EXT header | 14-pin 2.54 mm; **fully consumed by the Cap** (no pass-through) | [V] [3][6] |

## Original Cardputer vs ADV

Firmware built only for the original Cardputer will mostly boot and display on the ADV, but **the keyboard, speaker and mic will not work**. Its keyboard scan also drives the ADV's shared internal I²C pins (G8/G9/G11) as push-pull outputs, which is out of spec for the devices on that bus [I from V]. **Use only ADV-aware builds.**

A build is ADV-aware if it uses M5Unified with ADV support (commit `b21936b`, 2025-08-05, or later) or M5Cardputer ≥ 1.1.0, or if it ships its own TCA8418 driver [V] [20][21]. Unchanged between the two models: display, SD, IR (G44), Grove G1/G2 and the battery ADC on G10.

## Pin map (ADV + Cap + SD + Grove + EXT)

| GPIO | Function | Bus / peripheral | Shared / conflict | Conf. |
|---|---|---|---|---|
| G0 | BOOT button, 10k pull-up | strapping | must be high at reset for normal boot | [V] |
| G1 | Grove pin 1 (SCL), 10k pull-up | Ex_I2C / UART / GPIO | free with Cap fitted | [V] |
| G2 | Grove pin 2 (SDA), 10k pull-up | Ex_I2C / UART / GPIO | free with Cap fitted | [V] |
| G3 | EXT RESET → SX1262 NRESET | Cap | — | [V] |
| G4 | EXT INT → SX1262 DIO1 (IRQ) | Cap | RTC-capable (sleep wake) [I] | [V] |
| G5 | EXT CS → SX1262 NSS | SPI | — | [V] |
| G6 | EXT BUSY → SX1262 BUSY | Cap | — | [V] |
| G7 | internal FPC only | — | not on EXT/Grove | [V] |
| G8 | Internal I²C SDA | keyboard, codec, IMU, Cap IO expander | also on EXT, Cap Grove | [V] |
| G9 | Internal I²C SCL | same | same | [V] |
| G10 | VBAT ÷ 2 | ADC1 | — | [V] |
| G11 | TCA8418 INT | keyboard | original-only firmware drives it | [V] |
| G12 | microSD CS | SPI | — | [V] |
| G13 | ESP TX → GNSS RX | UART | free without Cap | [V] |
| G14 | SPI MOSI | SD + LoRa | **shared** | [V] |
| G15 | ESP RX ← GNSS TX | UART | free without Cap | [V] |
| G19/G20 | USB D−/D+ | USB-Serial/JTAG | — | [V] |
| G21 | WS2812 RGB LED | RMT | LED power gated by G38 | [V] |
| G33–G37 | LCD RST, DC, MOSI, SCK, CS | LCD SPI (separate host) | — | [V] |
| G38 | Backlight enable **and** RGB LED power | — | — | [V] |
| G39 | SPI MISO | SD + LoRa | **shared** | [V] |
| G40 | SPI SCK | SD + LoRa | **shared** | [V] |
| G41–G43 | I²S BCLK, DOUT, LRCK | ES8311 | — | [V] |
| G44 | IR LED | RMT/LEDC | — | [V] |
| G46 | ES8311 ASDOUT (mic data) | I²S | strapping pin; must be low at reset | [V] |

### Internal I²C address map (G8/G9)

| Address | Device | Notes |
|---|---|---|
| 0x18 | ES8311 audio codec | |
| 0x34 | TCA8418 keyboard | Board detection probes this address |
| 0x43 | PI4IOE5V6408 IO expander (Cap) | **P0 powers the LoRa RF switch.** Careless writes disable the RF path |
| 0x69 | BMI270 IMU | |

Attach user sensors to the **Grove port (G1/G2)**, not the internal bus. M5Unified owns G8/G9 [V] [18][21].

## Cap LoRa-1262

- **Radio [V]:** SX1262 with a 32 MHz TCXO driven from DIO3. The integrated filter/balun is a Johanson 0900FM15K0039, rated **862–928 MHz**, so the hardware covers both the EU 868 and US 915 bands [7][12]. M5 sells a single SKU described as "868–923 MHz" [6].
- **RF switch [V]:** FM8625H. CTRL comes from SX1262 DIO2. **VDD comes from IO expander 0x43 pin P0**, which firmware must drive high before the radio can transmit or receive through the antenna [6][15].
- **TCXO voltage [?][HW]:** the schematic note and M5 examples use **3.0 V**, and the TCXO part's listed supply range is 2.85–3.15 V. Meshtastic and zbruceli/meshcore_cardputer use **1.8 V**; a source comment there reports 3.3 V "heard the mesh, never heard back" [6][15][16][18][19]. This is unresolved and an upstream-evidence opportunity.
- **GNSS [V]:** ATGM336H-6N on UART (ESP TX G13 / RX G15, 115200 8N1). **PPS is not connected, and the module is always powered**: ~33 mA whenever the Cap is fitted and the switch is on. Software standby via CASIC `$PCAS12` is possible in principle [HW] [6][25]. M5 warns that LoRa TX degrades GNSS reception [15].
- **Shared SPI [V]:** SD and SX1262 share G40/G14/G39 with separate CS lines (SD G12, LoRa G5). Any firmware using both needs one SPI host, a bus lock, and SD CS held high while the radio is active [14][18].
- **No hot-swap. Never power up without the antenna** [6]. M5's Mesh Kit guide says to remove the Cap before flashing; no reason is given [?] [10].

## Antenna and US operation

- US LoRa operation uses 902–928 MHz. **The ADV factory demo's LoRa Chat app hard-codes 868.0 MHz**, which is outside the US band, and never enables the RF switch. Do not use it in the US [V] [14].
- The supplied 3 dBi RP-SMA antenna has no published band; the one in this kit is labelled 868 MHz. At 915 MHz an 868-tuned antenna is probably a modest *efficiency* loss: roughly 0.5–2.5 dB, about 5–25% of free-space range [I]. The SX1262 is specified to survive VSWR up to 10:1, so damage is unlikely [V] [9].
- The real hazards are **transmitting with no antenna, an SMA/RP-SMA connector mismatch, or the RF switch unpowered** [V/I].
- **RF gate before any experimental TX** (owner approval required):
  1. Antenna and connector verified (915 MHz antenna, or SWR measured).
  2. Firmware region set to US.
  3. TX power within the regional preset.

## Power

Published figures (M5, at 4.2 V) [V] [1][6]:

| State | Current |
|---|---|
| Side switch off | 0.23 µA |
| Operating (display on) | 120.2 mA |
| Wi-Fi | 132.3 mA |
| BLE | 154.6 mA |
| Cap GNSS (always on) | 33.1 mA |
| Cap LoRa (state unspecified) | 163.4 mA @ 5 V |

- **Always-on loads [V schematic / I]:** the 5 V boost converter is always enabled, so the Cap and Grove 5 V cannot be power-gated from firmware. With the Cap fitted, GNSS dominates any sleep budget.
- **Runtime:** no measured community figures were found. A rough budget with display on + GNSS + LoRa RX is about 165 mA, i.e. roughly **8 h** on 1500 mAh [I, unmeasured]. One firmware maintainer reports about 200 mA with the screen on and about 60 mA in light sleep with GPS awake [S] [18].
- **While on USB**, G10 reads the charger node (~4.2 V), so the battery percentage is meaningless while plugged in [I].
- A benchmark method is proposed in the backlog: an inline USB-C meter with the side switch off for per-mode load, plus on-device voltage logging for rundown tests.

## Electrical rules for expansion

- **ESP32-S3 GPIOs are not 5 V tolerant** (VIH max = VDD + 0.3 V) [V] [13].
- **Grove 5 V source is selectable [?][HW]:** an internal SPDT switch picks either the boost output (present on battery) or USB VBUS (present only on USB). Measure pin 3 before relying on it. There is no 3.3 V pin on Grove.
- **Back-feed hazard [I from V schematic]:** USB VBUS sits behind only a PPTC fuse. **Never apply 5 V to EXT 5VIN, or to Grove when it is on VBUS, while USB is connected.** Never join 5 V rails between the Cardputer and a Flipper, Raspberry Pi or adapter. Share **GND and signals only**.
- **USB-UART adapters:** use a **TTL** adapter jumpered to **3.3 V** (never RS-232 levels). Connect GND, TX→RX and RX←TX on Grove G1/G2, and leave VCC unconnected.
- **CH341A programmers:** stock boards commonly put **5 V on the data lines** even in 3.3 V mode [S] [29]. **Do not connect one to Cardputer GPIO.** The flash is in-package, so a CH341A is not a recovery path for this device anyway.
- **Flipper Zero:** 3.3 V I/O, 20 mA per pin. Common ground only; do not tie 5 V pins [V] [26].
- **I²C sensors:** M5 Units take 5 V and use 3.3 V logic [S]. For third-party breakouts, **check which rail the pull-ups go to** before connecting: pull-ups to 5 V exceed GPIO limits. PaHUB v2 (PCA9548A) at 0x70 collides with the ENV III's QMP6988 [V] [27][28].
- **Grove is not** a PC fan header, Qwiic/STEMMA-QT, or a battery connector. Trust pin positions, not wire colours.

## ROM download mode (for backup/flash; owner-operated)

With the side switch **off**, hold **G0**, connect USB-C, then release G0 [V] [1]. The display should stay dark. Strapping requires G0 low and G46 low at reset [V] [13]. Whether the Cap interferes with entering download mode is [?][HW]. See [the backup runbook](../guides/meshcore-identity-backup.md).

## Observed on the lab's device

One Cardputer ADV with its Cap LoRa-1262, during the migration rehearsal (2026-12-02, #5), the disposable session (2026-12-05 to 2026-12-07, #51) and Stage 8 (2026-12-10, #5). These are observations made while running firmware, not hardware characterisation.

- **Flash:** Stage 8's full reads were each 8,388,608 bytes (8 MiB), verified against the device with esptool's `verify-flash` [V device].
- **Security features off:** no secure boot and no flash encryption on the reads [V device]. Keep it that way: the project never enables them.
- **Download mode:** entered with G0 as [below](#rom-download-mode-for-backupflash-owner-operated). The lab's procedure removes the Cap first, so whether the Cap interferes is still open [?][HW].
- **LoRa with TCXO at 1.8 V:** zbruceli MeshCore builds, which drive the TCXO at 1.8 V, exchanged direct and private-channel messages both ways with a peer node on the US preset (about 910 MHz), with the Cap and a 915 MHz antenna fitted (owner's observations, last on 2026-12-10) [V device]. That shows the radio works at 1.8 V; the distance wasn't recorded. It measures neither frequency error nor margin, so the [TCXO question](#cap-lora-1262) stays open.
- **Not exercised:** GNSS, the speaker and microphone, IR, Grove, battery capacity and current draw.
- **Firmware behaviour seen only without the Cap** (not a hardware finding): with the Cap removed, MeshCore's phone link over Bluetooth failed, and MeshCore took about 10 s longer to start (owner's stopwatch). From source, the slower start is MeshCore's SX1262 probe retrying for about 10 s when no radio answers: established from source, not yet confirmed on hardware. The phone-link failure follows from the same `radio_ok` gate, under which MeshCore's main loop never services the companion link [V zbruceli `src/main.cpp:293-297` @ `a06ed3a`, unchanged in the lab build; #80].

## Open hardware questions (validation checklist)

1. Grove 5 V source switch position: measure pin 3 with USB unplugged, then plugged in.
2. Antenna: SWR at 902–928 MHz, connector gender, label. A 915 MHz antenna has been in use since 2026-12-06; its SWR hasn't been measured.
3. TCXO voltage: frequency error at 1.8 V vs 3.0 V (packets from a known node or an SDR). Requires firmware changes, so approval first. Two-way messaging at 1.8 V works ([observed](#observed-on-the-labs-device)); the error and margin are unmeasured.
4. Real battery capacity (1500 vs 1750 mAh), charge current, runtime per mode.
5. Sleep current with and without the Cap; GNSS `$PCAS12` standby effectiveness.
6. Why M5 says to remove the Cap before flashing; whether the Cap affects download mode. The lab's procedure removes it first, so this is untested.
7. Reboot on USB disconnect (reported for Meshtastic on this board) [S] [23].
8. FCC ID / labels on K152/U214.

## Sources

Accessed 2026-11-30. Detailed notes, schematic hashes and further sources are kept locally in `.project-plans/research/2026-11-30_cardputer-adv-cap-lora-hardware.md`.

1. M5Stack docs, Cardputer-Adv (K132-Adv). https://docs.m5stack.com/en/core/Cardputer-Adv
2. M5Stack docs, Cardputer (original). https://docs.m5stack.com/en/core/Cardputer
3. Cardputer-Adv schematic v1.0 (2025-06-20). https://m5stack-doc.oss-cn-shenzhen.aliyuncs.com/1178/Sch_M5CardputerAdv_v1.0_2025_06_20_17_19_58.pdf
4. M5Stack docs, Stamp-S3A + schematic v0.3.3. https://docs.m5stack.com/en/core/Stamp-S3A
5. M5Stack docs, Cardputer Mesh Kit (K152). https://docs.m5stack.com/en/core/Cardputer_Mesh_Kit
6. M5Stack docs, Cap LoRa-1262 (U214) + schematic V1.1. https://docs.m5stack.com/en/cap/Cap_LoRa-1262
7. Stamp LoRa-1262 Mini schematic A1 (2025-08-27). https://m5stack-doc.oss-cn-shenzhen.aliyuncs.com/1208/NEW-1262-SCH_A1-Lora_2025_08_27_10_58_52.pdf
9. Semtech SX1261/2 datasheet Rev 2.2. https://m5stack-doc.oss-cn-shenzhen.aliyuncs.com/1177/DS_SX1261_2_V2-2.pdf
10. M5Stack guide, Meshtastic on Cardputer Mesh Kit. https://docs.m5stack.com/en/guide/cardputer_mesh_kit/meshtastic
12. Johanson 0900FM15K0039001E. https://www.johansontechnology.com/products/chipset-specific-rf-front-end/semtech/0900fm15k0039001e/
13. Espressif ESP32-S3 Series Datasheet v2.2. https://documentation.espressif.com/esp32-s3_datasheet_en.html
14. m5stack/M5Cardputer-UserDemo, branch CardputerADV @ `9d71903` (2026-11-05). https://github.com/m5stack/M5Cardputer-UserDemo/tree/CardputerADV
15. M5Stack Arduino docs, Cap LoRa868 / LoRa-1262 examples. https://docs.m5stack.com/en/arduino/projects/cap/cap_lora868
16. meshtastic/firmware @ `3447d50` (2026-11-30), `variants/esp32s3/m5stack_cardputer_adv/`. https://github.com/meshtastic/firmware
17. M5Stack Arduino docs, Cardputer battery. https://docs.m5stack.com/en/arduino/m5cardputer/battery
18. zbruceli/meshcore_cardputer v0.5.0 (`a06ed3a`): `platformio.ini`, `src/target.cpp`. https://github.com/zbruceli/meshcore_cardputer
19. LCSC listing, Epson X1G0041310042 TCXO [S]. https://lcsc.com/product-detail/Temperature-Compensated-Crystal-Oscillators-TCXO_Seiko-Epson-X1G0041310042_C7527384.html
20. m5stack/M5Cardputer @ `bf64d31` (ADV support since 1.1.0). https://github.com/m5stack/M5Cardputer
21. m5stack/M5Unified @ `fb20bf9` (0.3.1) and M5GFX @ `504242a`. https://github.com/m5stack/M5Unified
23. meshtastic/firmware issues #7985, #10960 [S]. https://github.com/meshtastic/firmware/issues/7985
25. CASIC receiver protocol spec V6.3.2 (`$PCAS12`). https://m5stack-doc.oss-cn-shenzhen.aliyuncs.com/1173/CASIC_Multi-mode_Satellite_Navigation_Receiver_Protocol_Specification.pdf
26. Flipper docs, GPIO & modules. https://docs.flipper.net/zero/gpio-and-modules
27. M5Stack docs, product I²C address list. https://docs.m5stack.com/en/product_i2c_addr
28. M5Stack docs, Unit PaHUB v2. https://docs.m5stack.com/en/unit/pahub2
29. CH341A 5 V data-line issue [S]. https://github.com/OpenIPC/wiki/blob/master/en/hardware-programmer-ch341a-voltage-fix.md

Source numbering follows the local research notes; gaps are sources not cited here.
