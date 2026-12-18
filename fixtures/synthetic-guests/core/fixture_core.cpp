#include "fixture_core.h"

#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstring>

namespace fx {

// ------------------------------------------------------------------ SHA-256

namespace {
const uint32_t K[64] = {
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2};
inline uint32_t rotr(uint32_t x, int n) { return (x >> n) | (x << (32 - n)); }
} // namespace

void Sha256::reset() {
    static const uint32_t init[8] = {0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
                                     0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19};
    std::memcpy(h_, init, sizeof h_);
    n_ = 0;
    total_ = 0;
}

void Sha256::block(const uint8_t *p) {
    uint32_t w[64];
    for (int i = 0; i < 16; ++i)
        w[i] = uint32_t(p[4 * i]) << 24 | uint32_t(p[4 * i + 1]) << 16 | uint32_t(p[4 * i + 2]) << 8 | p[4 * i + 3];
    for (int i = 16; i < 64; ++i) {
        uint32_t s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >> 3);
        uint32_t s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >> 10);
        w[i] = w[i - 16] + s0 + w[i - 7] + s1;
    }
    uint32_t a = h_[0], b = h_[1], c = h_[2], d = h_[3], e = h_[4], f = h_[5], g = h_[6], h = h_[7];
    for (int i = 0; i < 64; ++i) {
        uint32_t t1 = h + (rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25)) + ((e & f) ^ (~e & g)) + K[i] + w[i];
        uint32_t t2 = (rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22)) + ((a & b) ^ (a & c) ^ (b & c));
        h = g; g = f; f = e; e = d + t1; d = c; c = b; b = a; a = t1 + t2;
    }
    h_[0] += a; h_[1] += b; h_[2] += c; h_[3] += d; h_[4] += e; h_[5] += f; h_[6] += g; h_[7] += h;
}

void Sha256::update(const uint8_t *data, size_t len) {
    total_ += len;
    while (len) {
        size_t take = 64 - n_ < len ? 64 - n_ : len;
        std::memcpy(buf_ + n_, data, take);
        n_ += take; data += take; len -= take;
        if (n_ == 64) { block(buf_); n_ = 0; }
    }
}

void Sha256::final(uint8_t out[32]) {
    uint64_t bits = total_ * 8;
    uint8_t pad = 0x80;
    update(&pad, 1);
    uint8_t zero = 0;
    while (n_ != 56) update(&zero, 1);
    uint8_t len[8];
    for (int i = 0; i < 8; ++i) len[i] = uint8_t(bits >> (56 - 8 * i));
    update(len, 8);
    for (int i = 0; i < 8; ++i)
        for (int j = 0; j < 4; ++j) out[4 * i + j] = uint8_t(h_[i] >> (24 - 8 * j));
    reset();
}

std::string Sha256::hex(const uint8_t d[32]) {
    static const char *x = "0123456789abcdef";
    std::string s;
    for (int i = 0; i < 32; ++i) { s += x[d[i] >> 4]; s += x[d[i] & 15]; }
    return s;
}

std::string Sha256::hexOf(const uint8_t *data, size_t len) {
    Sha256 h;
    h.update(data, len);
    uint8_t d[32];
    h.final(d);
    return hex(d);
}

// ------------------------------------------------------------------ profiles and plans

const char *profileName(Profile p) {
    static const char *n[kProfiles] = {"empty", "p25", "p75", "near-full"};
    return size_t(p) < kProfiles ? n[size_t(p)] : "?";
}

bool profileFromName(const char *name, Profile &out) {
    for (size_t i = 0; i < kProfiles; ++i)
        if (name && std::strcmp(name, profileName(Profile(i))) == 0) { out = Profile(i); return true; }
    return false;
}

uint32_t profilePermille(Profile p) {
    static const uint32_t v[kProfiles] = {0, 250, 750, 850};
    return size_t(p) < kProfiles ? v[size_t(p)] : 0;
}

std::vector<FileSpec> planFiles(Profile p, uint32_t partitionSize) {
    std::vector<FileSpec> out;
    uint64_t left = uint64_t(partitionSize) * profilePermille(p) / 1000 * kPayloadPercent / 100;
    for (uint32_t i = 0; left > 0; ++i) {
        uint32_t size = left >= kChunk ? kChunk : uint32_t(left);
        char path[24];
        std::snprintf(path, sizeof path, "%s/%03u.bin", kDataDir, unsigned(i));
        out.push_back({path, size});
        left -= size;
    }
    return out;
}

uint64_t payloadBytes(const std::vector<FileSpec> &specs) {
    uint64_t n = 0;
    for (const FileSpec &s : specs) n += s.size;
    return n;
}

uint32_t modelBlocks(const std::vector<FileSpec> &specs) {
    uint32_t n = 0;
    for (const FileSpec &s : specs) n += (s.size + 3999) / 4000;
    return n;
}

// ------------------------------------------------------------------ deterministic content

namespace {
uint64_t fnv1a(const char *s) {
    uint64_t h = 0xcbf29ce484222325ULL;
    for (; *s; ++s) h = (h ^ uint8_t(*s)) * 0x100000001b3ULL;
    return h;
}
uint64_t mix(uint64_t z) {
    z = (z ^ (z >> 30)) * 0xbf58476d1ce4e5b9ULL;
    z = (z ^ (z >> 27)) * 0x94d049bb133111ebULL;
    return z ^ (z >> 31);
}
uint64_t fileKey(const Identity &id, uint32_t index) {
    return mix(fnv1a(id.appId) ^ mix(id.seed) ^ mix(uint64_t(index) + 1));
}
} // namespace

void generate(const Identity &id, uint32_t index, uint64_t offset, uint8_t *out, size_t len) {
    const uint64_t key = fileKey(id, index);
    for (size_t i = 0; i < len; ++i) {
        uint64_t pos = offset + i;
        uint64_t word = mix(key + (pos / 8 + 1) * 0x9e3779b97f4a7c15ULL);
        out[i] = uint8_t(word >> (8 * (pos % 8)));
    }
}

std::string expectedFileSha(const Identity &id, uint32_t index, uint32_t size) {
    Sha256 h;
    uint8_t buf[256];
    for (uint32_t off = 0; off < size;) {
        size_t n = size - off < sizeof buf ? size - off : sizeof buf;
        generate(id, index, off, buf, n);
        h.update(buf, n);
        off += uint32_t(n);
    }
    uint8_t d[32];
    h.final(d);
    return Sha256::hex(d);
}

// ------------------------------------------------------------------ manifest

namespace {
std::string seedHex(uint64_t seed) {
    char b[24];
    std::snprintf(b, sizeof b, "0x%016llx", (unsigned long long)seed);
    return b;
}
const char *kManifestHead = "fixture-manifest 1\n";
} // namespace

std::string buildManifest(const Identity &id, Profile p, uint32_t partitionSize) {
    std::string m = kManifestHead;
    m += std::string("app ") + id.appId + "\n";
    m += "seed " + seedHex(id.seed) + "\n";
    m += std::string("profile ") + profileName(p) + "\n";
    m += "partition_size " + std::to_string(partitionSize) + "\n";
    std::vector<FileSpec> specs = planFiles(p, partitionSize);
    for (size_t i = 0; i < specs.size(); ++i)
        m += "file " + std::to_string(specs[i].size) + " " + expectedFileSha(id, uint32_t(i), specs[i].size) +
             " " + specs[i].path + "\n";
    m += "manifest_sha256 " + Sha256::hexOf(reinterpret_cast<const uint8_t *>(m.data()), m.size()) + "\n";
    return m;
}

std::string manifestSha(const Identity &id, Profile p, uint32_t partitionSize) {
    std::string m = buildManifest(id, p, partitionSize);
    return Sha256::hexOf(reinterpret_cast<const uint8_t *>(m.data()), m.size());
}

// ------------------------------------------------------------------ operations

namespace {
bool writeAll(Storage &fs, const char *path, const std::string &text) {
    std::unique_ptr<Writer> w = fs.create(path);
    return w && w->write(reinterpret_cast<const uint8_t *>(text.data()), text.size()) && w->close();
}

bool readAll(Storage &fs, const char *path, std::string &out) {
    out.clear();
    return fs.read(path, [&out](const uint8_t *d, size_t n) { out.append(reinterpret_cast<const char *>(d), n); });
}

bool parseCounter(const std::string &s, uint32_t &n) {
    if (s.size() < 6 || s.compare(0, 5, "boot ") != 0 || s.back() != '\n') return false;
    if (s.size() > 7 && s[5] == '0') return false; // canonical decimal: no leading zeros
    uint64_t v = 0;
    for (size_t i = 5; i + 1 < s.size(); ++i) {
        if (s[i] < '0' || s[i] > '9' || (v = v * 10 + uint32_t(s[i] - '0')) > 0xFFFFFFFEull) return false;
    }
    n = uint32_t(v);
    return s.size() > 6;
}
} // namespace

bool provision(Storage &fs, const Identity &id, Profile p, uint32_t partitionSize) {
    std::vector<Storage::Entry> old;
    if (!fs.list(kDataDir, old)) return false;
    for (const Storage::Entry &f : old)
        if (!f.dir && !fs.remove(f.path.c_str())) return false;
    fs.remove(kManifestPath); // a state being rewritten has no manifest until it is complete
    std::vector<FileSpec> specs = planFiles(p, partitionSize);
    for (size_t i = 0; i < specs.size(); ++i) {
        std::unique_ptr<Writer> w = fs.create(specs[i].path.c_str());
        if (!w) return false;
        uint8_t buf[256];
        for (uint32_t off = 0; off < specs[i].size;) {
            size_t n = specs[i].size - off < sizeof buf ? specs[i].size - off : sizeof buf;
            generate(id, uint32_t(i), off, buf, n);
            if (!w->write(buf, n)) return false;
            off += uint32_t(n);
        }
        if (!w->close()) return false;
    }
    return writeAll(fs, kNotePath, std::string("note from ") + id.appId + "\n") && writeAll(fs, kCounterPath, "boot 0\n") &&
           writeAll(fs, kManifestPath, buildManifest(id, p, partitionSize));
}

uint32_t bumpBootCounter(Storage &fs) {
    std::string s;
    uint32_t n = 0;
    if (!readAll(fs, kCounterPath, s) || !parseCounter(s, n)) return 0;
    ++n;
    return writeAll(fs, kCounterPath, "boot " + std::to_string(n) + "\n") ? n : 0;
}

bool appendNote(Storage &fs, const char *text) {
    std::string s;
    readAll(fs, kNotePath, s);
    if (s.size() > 512) s.clear(); // a short note; keep it from growing the volume
    if (s.empty() || s.back() != '\n') s = "note from ?\n"; // never write a headerless note
    return writeAll(fs, kNotePath, s + text + "\n");
}

const char *failName(Fail f) {
    switch (f) {
        case Fail::None: return "none";
        case Fail::ManifestMissing: return "manifest-missing";
        case Fail::ManifestMalformed: return "manifest-malformed";
        case Fail::ManifestHashBad: return "manifest-hash-bad";
        case Fail::WrongApp: return "wrong-app";
        case Fail::WrongSeed: return "wrong-seed";
        case Fail::WrongPartition: return "wrong-partition-size";
        case Fail::ProfileUnknown: return "profile-unknown";
        case Fail::NotMounted: return "not-mounted";
        case Fail::NoteBad: return "note-bad";
        case Fail::ManifestMismatch: return "manifest-mismatch";
        case Fail::FileMissing: return "file-missing";
        case Fail::FileSizeBad: return "file-size-bad";
        case Fail::FileHashBad: return "file-hash-bad";
        case Fail::ExtraFile: return "extra-file";
        case Fail::CounterBad: return "counter-bad";
    }
    return "?";
}

namespace {
bool walk(Storage &fs, const std::string &dir, std::vector<std::string> &files) {
    std::vector<Storage::Entry> entries;
    if (!fs.list(dir.c_str(), entries)) return false;
    for (const Storage::Entry &e : entries) {
        if (e.dir) {
            if (!walk(fs, e.path, files)) return false;
        } else {
            files.push_back(e.path);
        }
    }
    return true;
}
struct Collector {
    Report &r;
    void add(Fail f, const std::string &path) {
        if (r.first == Fail::None) { r.first = f; r.firstPath = path; }
        if (r.detail.size() < 400) r.detail += std::string(failName(f)) + (path.empty() ? "" : " " + path) + "\n";
    }
};

// Line `key value` at the start of `line`; returns the value.
bool keyed(const std::string &line, const char *key, std::string &value) {
    size_t k = std::strlen(key);
    if (line.size() <= k + 1 || line.compare(0, k, key) != 0 || line[k] != ' ') return false;
    value = line.substr(k + 1);
    return true;
}
} // namespace

std::string fingerprint(Storage &fs, bool includeCounter) {
    std::vector<std::string> files;
    if (!walk(fs, "/", files)) return "";
    std::sort(files.begin(), files.end());
    Sha256 h;
    for (const std::string &f : files) {
        if (!includeCounter && f == kCounterPath) continue;
        std::string content;
        readAll(fs, f.c_str(), content);
        h.update(reinterpret_cast<const uint8_t *>(f.c_str()), f.size() + 1);
        uint8_t len[4];
        for (int i = 0; i < 4; ++i) len[i] = uint8_t(content.size() >> (8 * i));
        h.update(len, 4);
        h.update(reinterpret_cast<const uint8_t *>(content.data()), content.size());
    }
    uint8_t d[32];
    h.final(d);
    return Sha256::hex(d).substr(0, 12);
}

Report verify(Storage &fs, const Identity &id, uint32_t partitionSize) {
    Report r;
    Collector c{r};
    std::string text;
    if (!fs.exists(kManifestPath) || !readAll(fs, kManifestPath, text)) {
        c.add(Fail::ManifestMissing, kManifestPath);
        return r;
    }
    // Header: fixed order, exactly as buildManifest writes it.
    std::vector<std::string> lines;
    for (size_t pos = 0; pos < text.size();) {
        size_t nl = text.find('\n', pos);
        if (nl == std::string::npos) { c.add(Fail::ManifestMalformed, "no final newline"); return r; }
        lines.push_back(text.substr(pos, nl - pos));
        pos = nl + 1;
    }
    std::string v;
    if (lines.size() < 6 || lines[0] != "fixture-manifest 1" || !keyed(lines[1], "app", v)) {
        c.add(Fail::ManifestMalformed, "header");
        return r;
    }
    // The trailing hash covers every byte before its own line.
    const std::string &last = lines.back();
    std::string want;
    size_t lastStart = text.size() - last.size() - 1;
    if (!keyed(last, "manifest_sha256", want) ||
        want != Sha256::hexOf(reinterpret_cast<const uint8_t *>(text.data()), lastStart)) {
        c.add(Fail::ManifestHashBad, kManifestPath);
        return r;
    }
    if (v != id.appId) { c.add(Fail::WrongApp, v); return r; }
    Profile profile;
    std::string seed, prof, part;
    if (!keyed(lines[2], "seed", seed) || !keyed(lines[3], "profile", prof) || !keyed(lines[4], "partition_size", part)) {
        c.add(Fail::ManifestMalformed, "header");
        return r;
    }
    if (seed != seedHex(id.seed)) { c.add(Fail::WrongSeed, seed); return r; }
    if (!profileFromName(prof.c_str(), profile)) { c.add(Fail::ProfileUnknown, prof); return r; }
    if (part != std::to_string(partitionSize)) { c.add(Fail::WrongPartition, part); return r; }
    r.profile = profile;
    // The manifest must be exactly the one this identity and profile generate: a copy of
    // another app's manifest with its hash repaired still fails here.
    if (text != buildManifest(id, profile, partitionSize)) { c.add(Fail::ManifestMismatch, kManifestPath); return r; }

    std::vector<FileSpec> specs = planFiles(profile, partitionSize);
    for (size_t i = 0; i < specs.size(); ++i) {
        r.files++;
        if (!fs.exists(specs[i].path.c_str())) { r.bad++; c.add(Fail::FileMissing, specs[i].path); continue; }
        Sha256 h;
        uint32_t size = 0;
        bool ok = fs.read(specs[i].path.c_str(), [&](const uint8_t *d, size_t n) { h.update(d, n); size += uint32_t(n); });
        uint8_t digest[32];
        h.final(digest);
        if (!ok) { r.bad++; c.add(Fail::FileMissing, specs[i].path); continue; }
        if (size != specs[i].size) { r.bad++; c.add(Fail::FileSizeBad, specs[i].path); continue; }
        if (Sha256::hex(digest) != expectedFileSha(id, uint32_t(i), specs[i].size)) {
            r.bad++;
            c.add(Fail::FileHashBad, specs[i].path);
        }
    }
    // Everything on the volume must be one of the fixture's own files: nothing stray at the top
    // level or under /data, however deep.
    std::vector<std::string> present;
    if (!walk(fs, "/", present)) {
        c.add(Fail::ManifestMalformed, "volume not listable");
    } else {
        for (const std::string &f : present) {
            bool known = f == kManifestPath || f == kCounterPath || f == kNotePath;
            for (size_t i = 0; i < specs.size() && !known; ++i) known = specs[i].path == f;
            if (!known) { r.bad++; c.add(Fail::ExtraFile, f); }
        }
    }
    std::string cs;
    if (!readAll(fs, kCounterPath, cs) || !parseCounter(cs, r.counter)) c.add(Fail::CounterBad, kCounterPath);
    // The note is user-editable after its first line, which names the app that wrote it.
    std::string note;
    if (!readAll(fs, kNotePath, note)) {
        c.add(Fail::NoteBad, kNotePath);
    } else {
        r.noteBytes = uint32_t(note.size());
        const std::string head = std::string("note from ") + id.appId + "\n";
        if (note.compare(0, head.size(), head) != 0) c.add(Fail::NoteBad, kNotePath);
    }
    r.contentId = fingerprint(fs, false);
    r.stateId = fingerprint(fs, true);
    r.pass = r.first == Fail::None;
    return r;
}

Report notMounted() {
    Report r;
    r.first = Fail::NotMounted;
    r.detail = "not-mounted\n";
    return r;
}

std::string reportLine(const Report &r) {
    if (r.first == Fail::NotMounted) return "FAIL not-mounted";
    std::string s = r.pass ? "PASS " : "FAIL ";
    s += std::string(profileName(r.profile)) + " files=" + std::to_string(r.files);
    if (r.pass)
        return s + " note=" + std::to_string(r.noteBytes) + " counter=" + std::to_string(r.counter) +
               " id=" + r.contentId;
    return s + " " + failName(r.first) + (r.firstPath.empty() ? "" : " " + r.firstPath);
}

} // namespace fx
