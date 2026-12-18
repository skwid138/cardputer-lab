// Synthetic guest fixture: host-testable core (no Arduino, no flash, no radio).
//
// A fixture is one small application whose entire persistent state is a LittleFS volume on the
// guest data partition ("spiffs", 0x70000 bytes on the managed layout). Its state is a pure
// function of (app id, seed, profile, partition size), so a restore can be judged right or wrong
// byte for byte, and the state of one fixture never verifies as another's.
#ifndef FIXTURE_CORE_H
#define FIXTURE_CORE_H

#include <cstddef>
#include <cstdint>
#include <functional>
#include <memory>
#include <string>
#include <vector>

namespace fx {

// ---- SHA-256 (self-contained so the host tests need nothing but a C++17 compiler) ----
class Sha256 {
public:
    Sha256() { reset(); }
    void reset();
    void update(const uint8_t *data, size_t len);
    void final(uint8_t out[32]);
    static std::string hex(const uint8_t d[32]);
    static std::string hexOf(const uint8_t *data, size_t len);

private:
    void block(const uint8_t *p);
    uint32_t h_[8];
    uint8_t buf_[64];
    size_t n_;
    uint64_t total_;
};

// ---- the filesystem the fixture needs (LittleFS on the device, a map on the host) ----
class Writer {
public:
    virtual ~Writer() {}
    virtual bool write(const uint8_t *data, size_t len) = 0;
    virtual bool close() = 0; // false when the data did not all reach the filesystem
};

class Storage {
public:
    virtual ~Storage() {}
    // Creates or truncates `path` (parent directories are created as needed).
    virtual std::unique_ptr<Writer> create(const char *path) = 0;
    // Streams the file to `sink` in chunks; false when it cannot be opened or read.
    virtual bool read(const char *path, const std::function<void(const uint8_t *, size_t)> &sink) = 0;
    virtual bool exists(const char *path) = 0;
    // The entries directly in `dir` (not recursive), as absolute paths; true with none when `dir`
    // does not exist. The device's LittleFS lists one level at a time, so the core does the walk.
    struct Entry {
        std::string path;
        bool dir;
    };
    virtual bool list(const char *dir, std::vector<Entry> &out) = 0;
    virtual bool remove(const char *path) = 0;
};

// ---- identity and state profiles ----
struct Identity {
    const char *appId; // the lifecycle app id, [a-z0-9._-]
    uint64_t seed;
};

enum class Profile : uint8_t { Empty = 0, P25 = 1, P75 = 2, NearFull = 3 };
constexpr size_t kProfiles = 4;
const char *profileName(Profile p);
bool profileFromName(const char *name, Profile &out);
// Target occupancy in permille of the partition.
uint32_t profilePermille(Profile p);

constexpr uint32_t kChunk = 16000;      // generated file size: 4 LittleFS blocks incl. skip-list pointers
constexpr uint32_t kPayloadPercent = 97; // payload per block of partition (pointer and metadata overhead)
constexpr const char *kManifestPath = "/manifest.txt";
constexpr const char *kCounterPath = "/counter.txt";
constexpr const char *kNotePath = "/user/note.txt";
constexpr const char *kDataDir = "/data";

struct FileSpec {
    std::string path; // /data/NNN.bin
    uint32_t size;
};

// Payload bytes the generated files hold for `p`: partition * permille * 97% (rounded down to
// whole bytes); the files are full chunks and one remainder. Empty yields no files.
std::vector<FileSpec> planFiles(Profile p, uint32_t partitionSize);
uint64_t payloadBytes(const std::vector<FileSpec> &specs);
// Conservative LittleFS footprint of the generated files in 4 KiB blocks: ceil(size / 4000) per
// file (a block holds 4096 minus a few skip-list pointer bytes). Metadata and the small files
// come on top.
uint32_t modelBlocks(const std::vector<FileSpec> &specs);

// Deterministic content: bytes [offset, offset+len) of file `index` of `id`. Counter-based
// (SplitMix64 finaliser over a per-file key), so any range is computable without the rest.
void generate(const Identity &id, uint32_t index, uint64_t offset, uint8_t *out, size_t len);
std::string expectedFileSha(const Identity &id, uint32_t index, uint32_t size);

// The manifest text for a state (also its own expected value: verify recomputes it).
std::string buildManifest(const Identity &id, Profile p, uint32_t partitionSize);
std::string manifestSha(const Identity &id, Profile p, uint32_t partitionSize);

// ---- operations ----
// Writes the whole state: data files, the user note, the counter at 0, and the manifest last
// (a state without a manifest is incomplete and verifies FAIL). Existing /data files are
// removed first; the counter and note are reset. False on the first write failure.
bool provision(Storage &fs, const Identity &id, Profile p, uint32_t partitionSize);

// Reads the counter (canonical decimal), adds one and writes it back. 0 when the counter cannot be read or written.
uint32_t bumpBootCounter(Storage &fs);
// Appends a line to the editable note (user data: not part of the integrity set).
bool appendNote(Storage &fs, const char *text);

enum class Fail : uint8_t {
    None = 0,
    ManifestMissing,
    ManifestMalformed,
    ManifestHashBad,
    WrongApp,
    WrongSeed,
    WrongPartition,
    ProfileUnknown,
    NotMounted,
    NoteBad,
    ManifestMismatch, // a well-formed manifest that is not the expected one for this identity and profile
    FileMissing,
    FileSizeBad,
    FileHashBad,
    ExtraFile,
    CounterBad,
};
const char *failName(Fail f);

struct Report {
    bool pass = false;
    Profile profile = Profile::Empty;
    uint32_t files = 0;      // generated files checked
    uint32_t bad = 0;        // files that failed
    uint32_t counter = 0;    // the boot counter, when it parsed
    uint32_t noteBytes = 0;  // the editable note's size
    // Short state fingerprints (12 hex of SHA-256 over every file's path, length and content in
    // sorted path order). contentId leaves out the counter, so it is stable across reboots and
    // changes when data, manifest or note change; stateId includes the counter too. Empty when
    // the volume could not be walked.
    std::string contentId, stateId;
    Fail first = Fail::None; // the first failure, for the screen
    std::string firstPath;   // its file, when it has one
    std::string detail;      // one line per failure, capped
};
// Verifies the state against what `id` would have generated. Never trusts the manifest's digests
// alone: each file is hashed and compared with a digest regenerated from (id, profile).
Report verify(Storage &fs, const Identity &id, uint32_t partitionSize);
// "PASS p25 files=7 note=20 counter=3 id=0123456789ab" / "FAIL p25 files=7 file-hash-bad /data/002.bin"
std::string reportLine(const Report &r);
// The verdict for a volume that did not mount: FAIL not-mounted.
Report notMounted();
// First 12 hex of the fingerprint described at Report::contentId / stateId.
std::string fingerprint(Storage &fs, bool includeCounter);
} // namespace fx

#endif
