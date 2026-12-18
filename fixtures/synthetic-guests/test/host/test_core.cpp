// Host tests for the fixture core. Usage: test_core GOLDEN_FILE
#include "fake_storage.h"
#include "fixture_core.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <sstream>

using namespace fx;

static int failures = 0, checks = 0;
#define CHECK(c)                                                                                  \
    do {                                                                                          \
        ++checks;                                                                                 \
        if (!(c)) { ++failures; std::printf("  FAIL %s:%d  %s\n", __FILE__, __LINE__, #c); }       \
    } while (0)

static const uint32_t kPart = 0x70000;
static const Identity A{"fixture-a", 0xA11CE5EED0000001ULL};
static const Identity B{"fixture-b", 0xB0B5EED000000002ULL};
static const Profile kAll[] = {Profile::Empty, Profile::P25, Profile::P75, Profile::NearFull};

static std::string goldenPath;

static void test_sha256_and_golden_vectors_match_the_python_mirror() {
    std::ifstream in(goldenPath);
    CHECK(in.good());
    std::string line;
    int seen = 0;
    while (std::getline(in, line)) {
        std::istringstream s(line);
        std::string kind;
        s >> kind;
        if (kind == "sha256") {
            std::string msg, want;
            s >> msg >> want;
            CHECK(Sha256::hexOf(reinterpret_cast<const uint8_t *>(msg.data()), msg.size()) == want);
        } else {
            std::string app, seedText;
            s >> app >> seedText;
            Identity id{app.c_str(), std::strtoull(seedText.c_str(), nullptr, 16)};
            if (kind == "gen") {
                unsigned index, offset;
                std::string want;
                s >> index >> offset >> want;
                uint8_t b[16];
                generate(id, index, offset, b, 16);
                std::string h;
                for (uint8_t x : b) { char t[3]; std::snprintf(t, 3, "%02x", x); h += t; }
                CHECK(h == want);
            } else if (kind == "filesha") {
                unsigned index, size;
                std::string want;
                s >> index >> size >> want;
                CHECK(expectedFileSha(id, index, size) == want);
            } else if (kind == "manifest") {
                std::string prof, files, want;
                unsigned part;
                s >> prof >> part >> files >> want;
                Profile p;
                CHECK(profileFromName(prof.c_str(), p));
                CHECK(manifestSha(id, p, part) == want);
                CHECK(files == "files=" + std::to_string(planFiles(p, part).size()));
            }
        }
        ++seen;
    }
    CHECK(seen == 15);
}

static void test_generation_is_deterministic_and_random_access() {
    uint8_t whole[300], part[100], again[300];
    generate(A, 2, 0, whole, 300);
    generate(A, 2, 0, again, 300);
    CHECK(std::memcmp(whole, again, 300) == 0);
    generate(A, 2, 123, part, 100);
    CHECK(std::memcmp(whole + 123, part, 100) == 0);
    uint8_t other[300];
    generate(A, 3, 0, other, 300);
    CHECK(std::memcmp(whole, other, 300) != 0); // another file index
    generate(B, 2, 0, other, 300);
    CHECK(std::memcmp(whole, other, 300) != 0); // another app
    Identity a2{"fixture-a", A.seed + 1};
    generate(a2, 2, 0, other, 300);
    CHECK(std::memcmp(whole, other, 300) != 0); // another seed
}

static void test_occupancy_targets_fit_the_partition() {
    uint64_t last = 0;
    for (Profile p : kAll) {
        std::vector<FileSpec> specs = planFiles(p, kPart);
        uint64_t payload = payloadBytes(specs);
        uint64_t target = uint64_t(kPart) * profilePermille(p) / 1000 * kPayloadPercent / 100;
        CHECK(payload == target);
        CHECK(payload >= last); // profiles are ordered by occupancy
        last = payload;
        // Even the conservative block model leaves headroom for metadata and compaction.
        CHECK(uint64_t(modelBlocks(specs)) * 4096 <= uint64_t(kPart) * 95 / 100);
        for (const FileSpec &s : specs) CHECK(s.size > 0 && s.size <= kChunk);
    }
    CHECK(planFiles(Profile::Empty, kPart).empty());
    CHECK(profilePermille(Profile::NearFull) >= 800 && profilePermille(Profile::NearFull) < 1000);
    // A smaller partition scales down rather than overflowing.
    CHECK(payloadBytes(planFiles(Profile::NearFull, 0x20000)) < 0x20000);
}

static void test_provision_then_verify_passes_for_every_profile() {
    for (Profile p : kAll) {
        FakeStorage fs;
        CHECK(provision(fs, A, p, kPart));
        Report r = verify(fs, A, kPart);
        CHECK(r.pass);
        CHECK(r.profile == p);
        CHECK(r.files == planFiles(p, kPart).size());
        CHECK(r.counter == 0);
        CHECK(fs.used() <= kPart);
        CHECK(reportLine(r).rfind("PASS ", 0) == 0);
    }
}

static void test_boot_counter_and_user_note_do_not_disturb_integrity() {
    FakeStorage fs;
    CHECK(provision(fs, A, Profile::P25, kPart));
    CHECK(bumpBootCounter(fs) == 1);
    CHECK(bumpBootCounter(fs) == 2);
    CHECK(appendNote(fs, "edited by the owner"));
    Report r = verify(fs, A, kPart);
    CHECK(r.pass && r.counter == 2 && r.noteBytes > 10);
}

static void test_the_note_is_user_data_but_keeps_its_header_and_the_volume_has_no_strays() {
    FakeStorage base;
    CHECK(provision(base, A, Profile::P25, kPart));
    { // the owner may add text after the header
        FakeStorage fs = base;
        CHECK(appendNote(fs, "x"));
        CHECK(verify(fs, A, kPart).pass);
    }
    { // gone, emptied, another app's, or cut into the header: not this app's state
        FakeStorage gone = base;
        gone.files.erase(kNotePath);
        CHECK(verify(gone, A, kPart).first == Fail::NoteBad);
        for (const char *bad : {"", "note from fixture-b\n", "note from fixt", "note from fixture-a"}) {
            FakeStorage fs = base;
            fs.files[kNotePath] = bad;
            Report r = verify(fs, A, kPart);
            CHECK(!r.pass);
            CHECK(r.first == Fail::NoteBad);
        }
    }
    // Files anywhere else are strays: at the top level, under /user, or deep below /data.
    for (const char *stray : {"/foo.bin", "/user/other.txt", "/data/sub/x.bin", "/data/sub/deeper/y.bin", "/zzz/a"}) {
        FakeStorage fs = base;
        fs.files[stray] = "stray";
        Report r = verify(fs, A, kPart);
        CHECK(!r.pass);
        CHECK(r.first == Fail::ExtraFile);
        CHECK(r.firstPath == stray);
    }
}

static void test_the_fake_lists_one_level_like_the_device() {
    FakeStorage fs;
    fs.files["/a"] = "1";
    fs.files["/d/b"] = "2";
    fs.files["/d/e/c"] = "3";
    std::vector<Storage::Entry> out;
    CHECK(fs.list("/", out));
    CHECK(out.size() == 2); // /a and the directory /d
    out.clear();
    CHECK(fs.list("/d", out));
    CHECK(out.size() == 2); // /d/b and the directory /d/e
    out.clear();
    CHECK(fs.list("/missing", out) && out.empty());
}

static void test_the_fingerprint_tells_states_apart_and_is_reproducible() {
    FakeStorage a1, a2;
    CHECK(provision(a1, A, Profile::P25, kPart));
    CHECK(provision(a2, A, Profile::P25, kPart));
    Report r1 = verify(a1, A, kPart), r2 = verify(a2, A, kPart);
    CHECK(r1.contentId.size() == 12 && r1.stateId.size() == 12);
    CHECK(r1.contentId == r2.contentId && r1.stateId == r2.stateId); // identical states, identical ids
    CHECK(r1.contentId != r1.stateId);                                // the counter is in stateId only
    // Only the note differs: both ids change, the pass line changes (note= length and id=).
    FakeStorage note = a1;
    CHECK(appendNote(note, "edited"));
    Report rn = verify(note, A, kPart);
    CHECK(rn.pass && rn.contentId != r1.contentId && rn.stateId != r1.stateId);
    CHECK(reportLine(rn) != reportLine(r1));
    // Same length, different text: the note's length alone would not tell these apart.
    FakeStorage n1 = a1, n2 = a1;
    CHECK(appendNote(n1, "aaaa"));
    CHECK(appendNote(n2, "bbbb"));
    CHECK(n1.files[kNotePath].size() == n2.files[kNotePath].size());
    CHECK(verify(n1, A, kPart).contentId != verify(n2, A, kPart).contentId);
    // Only the counter differs: stateId changes, contentId (and so the id= on screen) does not.
    FakeStorage ctr = a1;
    CHECK(bumpBootCounter(ctr) == 1);
    Report rc = verify(ctr, A, kPart);
    CHECK(rc.pass && rc.counter == 1);
    CHECK(rc.stateId != r1.stateId && rc.contentId == r1.contentId);
    CHECK(reportLine(rc) != reportLine(r1)); // counter= is shown
    // A state is not its generation twin after a data change either, and apps never share ids.
    FakeStorage other;
    CHECK(provision(other, B, Profile::P25, kPart));
    CHECK(verify(other, B, kPart).contentId != r1.contentId);
    FakeStorage p75;
    CHECK(provision(p75, A, Profile::P75, kPart));
    CHECK(verify(p75, A, kPart).contentId != r1.contentId);
    CHECK(reportLine(verify(n1, A, kPart)) != reportLine(verify(n2, A, kPart))); // same note length: the id differs
    CHECK(reportLine(r1).find(" note=" + std::to_string(r1.noteBytes) + " ") != std::string::npos);
    // The fingerprint covers paths and lengths, not just the bytes, and not the listing order.
    FakeStorage p1, p2, p3, p4;
    p1.files["/a"] = "x";
    p2.files["/b"] = "x";
    CHECK(fingerprint(p1, true) != fingerprint(p2, true));
    p3.files["/a"] = std::string("x/b\0y", 5);
    p4.files["/a"] = "x";
    p4.files["/b"] = "y";
    CHECK(fingerprint(p3, true) != fingerprint(p4, true));
    FakeStorage rev = a1;
    rev.reverseList = true;
    CHECK(fingerprint(rev, true) == r1.stateId && fingerprint(rev, false) == r1.contentId);
    CHECK(verify(rev, A, kPart).pass);
    // Independent of insertion order; empty volume is well defined.
    FakeStorage empty;
    CHECK(fingerprint(empty, true).size() == 12);
    // Restoring a saved copy restores the fingerprint exactly.
    FakeStorage saved = note;
    FakeStorage restored;
    restored.files = saved.files;
    CHECK(verify(restored, A, kPart).contentId == rn.contentId);
}

static void test_an_unmounted_volume_is_a_visible_failure() {
    Report r = notMounted();
    CHECK(!r.pass && r.first == Fail::NotMounted);
    CHECK(reportLine(r) == "FAIL not-mounted");
}

static void test_every_generated_file_is_verified_for_every_profile() {
    for (Profile p : {Profile::P25, Profile::P75, Profile::NearFull}) {
        FakeStorage base;
        CHECK(provision(base, A, p, kPart));
        std::vector<FileSpec> specs = planFiles(p, kPart);
        for (const FileSpec &spec : specs) {
            for (uint32_t off : {0u, spec.size / 2, spec.size - 1}) {
                FakeStorage fs = base;
                fs.files[spec.path][off] ^= 0x80;
                Report r = verify(fs, A, kPart);
                CHECK(!r.pass && r.first == Fail::FileHashBad && r.firstPath == spec.path);
                CHECK(reportLine(r).rfind("FAIL ", 0) == 0);
            }
            FakeStorage cut = base;
            cut.files[spec.path].pop_back();
            CHECK(verify(cut, A, kPart).first == Fail::FileSizeBad);
            FakeStorage gone = base;
            gone.files.erase(spec.path);
            CHECK(verify(gone, A, kPart).first == Fail::FileMissing);
        }
    }
}

static void test_counter_is_never_invented() {
    FakeStorage fs;
    CHECK(bumpBootCounter(fs) == 0); // not provisioned
    CHECK(!fs.exists(kCounterPath));
    CHECK(provision(fs, A, Profile::Empty, kPart));
    fs.files[kCounterPath] = "boot x\n";
    CHECK(bumpBootCounter(fs) == 0);
    CHECK(verify(fs, A, kPart).first == Fail::CounterBad);
    fs.files[kCounterPath] = "boot 007\n"; // not canonical
    CHECK(verify(fs, A, kPart).first == Fail::CounterBad);
    fs.files[kCounterPath] = "boot 4294967295\n"; // would wrap
    CHECK(bumpBootCounter(fs) == 0);
    CHECK(fs.files[kCounterPath] == "boot 4294967295\n"); // left as it was
}

static void test_verify_detects_corruption_truncation_loss_and_extras() {
    FakeStorage base;
    CHECK(provision(base, A, Profile::P25, kPart));
    const std::string victim = "/data/002.bin";
    { // a flipped bit
        FakeStorage fs = base;
        fs.files[victim][5000] ^= 0x01;
        Report r = verify(fs, A, kPart);
        CHECK(!r.pass && r.first == Fail::FileHashBad && r.firstPath == victim && r.bad == 1);
    }
    { // truncated
        FakeStorage fs = base;
        fs.files[victim].resize(fs.files[victim].size() - 1);
        CHECK(verify(fs, A, kPart).first == Fail::FileSizeBad);
    }
    { // extended
        FakeStorage fs = base;
        fs.files[victim] += "x";
        CHECK(verify(fs, A, kPart).first == Fail::FileSizeBad);
    }
    { // missing
        FakeStorage fs = base;
        fs.files.erase(victim);
        CHECK(verify(fs, A, kPart).first == Fail::FileMissing);
    }
    { // an unlisted file among the generated ones
        FakeStorage fs = base;
        fs.files["/data/999.bin"] = "stray";
        CHECK(verify(fs, A, kPart).first == Fail::ExtraFile);
    }
    { // no manifest: an interrupted provision, or a wiped or reformatted volume
        FakeStorage fs = base;
        fs.files.erase(kManifestPath);
        CHECK(verify(fs, A, kPart).first == Fail::ManifestMissing);
        FakeStorage empty;
        CHECK(verify(empty, A, kPart).first == Fail::ManifestMissing);
    }
    { // a damaged manifest
        FakeStorage fs = base;
        fs.files[kManifestPath][30] ^= 0x01;
        Fail f = verify(fs, A, kPart).first;
        CHECK(f == Fail::ManifestHashBad || f == Fail::ManifestMalformed);
        FakeStorage cut = base;
        cut.files[kManifestPath].resize(cut.files[kManifestPath].size() - 3);
        CHECK(!verify(cut, A, kPart).pass);
        FakeStorage blank = base;
        blank.files[kManifestPath] = "";
        CHECK(!verify(blank, A, kPart).pass);
    }
    { // several failures are all counted
        FakeStorage fs = base;
        fs.files["/data/000.bin"][0] ^= 0xFF;
        fs.files["/data/001.bin"][0] ^= 0xFF;
        CHECK(verify(fs, A, kPart).bad == 2);
    }
}

static void test_one_apps_state_never_verifies_as_the_others() {
    for (Profile p : kAll) {
        FakeStorage fa, fb;
        CHECK(provision(fa, A, p, kPart));
        CHECK(provision(fb, B, p, kPart));
        CHECK(verify(fa, A, kPart).pass && verify(fb, B, kPart).pass);
        for (Report x : {verify(fa, B, kPart), verify(fb, A, kPart)}) {
            CHECK(x.first == Fail::WrongApp);
            CHECK(!x.pass);
            CHECK(reportLine(x).rfind("FAIL ", 0) == 0);
        }
        if (p != Profile::Empty) CHECK(fa.files["/data/000.bin"] != fb.files["/data/000.bin"]);
    }
    // A forged header does not help: the other app's files under this app's manifest fail on content.
    FakeStorage fa, fb;
    CHECK(provision(fa, A, Profile::P25, kPart));
    CHECK(provision(fb, B, Profile::P25, kPart));
    FakeStorage forged = fa; // A's manifest and counter
    for (auto &f : fb.files)
        if (f.first.rfind("/data/", 0) == 0) forged.files[f.first] = f.second;
    Report r = verify(forged, A, kPart);
    CHECK(!r.pass && r.first == Fail::FileHashBad);
    // Same app id, another seed (a regenerated fixture) is a different state too.
    Identity reseeded{"fixture-a", A.seed ^ 1};
    CHECK(verify(fa, reseeded, kPart).first == Fail::WrongSeed && !verify(fa, reseeded, kPart).pass);
    // A manifest of another app with a repaired self-hash is still caught by the exact comparison.
    FakeStorage repaired = fb;
    std::string m = buildManifest(B, Profile::P25, kPart);
    size_t at = m.find("app fixture-b");
    m.replace(at, 13, "app fixture-a");
    size_t nl = m.rfind("manifest_sha256");
    m = m.substr(0, nl);
    m += "manifest_sha256 " + Sha256::hexOf(reinterpret_cast<const uint8_t *>(m.data()), m.size()) + "\n";
    repaired.files[kManifestPath] = m;
    CHECK(verify(repaired, A, kPart).first == Fail::WrongSeed); // B's seed line is still there
    // ...and with the seed forged too, only the exact comparison stands in the way.
    std::string forgedM = buildManifest(B, Profile::P25, kPart);
    forgedM.replace(forgedM.find("app fixture-b"), 13, "app fixture-a");
    forgedM.replace(forgedM.find("0xb0b5eed000000002"), 18, "0xa11ce5eed0000001");
    forgedM = forgedM.substr(0, forgedM.rfind("manifest_sha256"));
    forgedM += "manifest_sha256 " + Sha256::hexOf(reinterpret_cast<const uint8_t *>(forgedM.data()), forgedM.size()) + "\n";
    repaired.files[kManifestPath] = forgedM;
    CHECK(verify(repaired, A, kPart).first == Fail::ManifestMismatch);
    CHECK(!verify(repaired, A, kPart).pass);
}

static void test_a_different_partition_size_is_a_different_state() {
    FakeStorage fs;
    CHECK(provision(fs, A, Profile::P75, kPart));
    CHECK(verify(fs, A, 0x80000).first == Fail::WrongPartition);
    CHECK(!verify(fs, A, 0x80000).pass);
}

static void test_reprovision_replaces_the_previous_state() {
    FakeStorage fs;
    CHECK(provision(fs, A, Profile::NearFull, kPart));
    CHECK(bumpBootCounter(fs) == 1);
    CHECK(provision(fs, A, Profile::P25, kPart)); // fewer files: no leftovers
    Report r = verify(fs, A, kPart);
    CHECK(r.pass && r.profile == Profile::P25 && r.counter == 0);
}

static void test_a_failed_provision_never_leaves_a_state_that_verifies() {
    // Fail the Nth write for every N: a state is either complete or it fails verification.
    FakeStorage probe;
    provision(probe, A, Profile::P25, kPart);
    for (long n = 0; n < 200; ++n) {
        FakeStorage fs;
        fs.failWriteAfter = n;
        bool ok = provision(fs, A, Profile::P25, kPart);
        fs.failWriteAfter = -1;
        if (ok) { CHECK(verify(fs, A, kPart).pass); break; }
        CHECK(!verify(fs, A, kPart).pass);
    }
    // A single transient write error or a failed close, anywhere, is reported, never papered over.
    for (long n = 0; n < 40; ++n) {
        FakeStorage once, close;
        once.failWriteOnce = n;
        close.failCloseAt = n;
        bool a = provision(once, A, Profile::P25, kPart);
        bool b = provision(close, A, Profile::P25, kPart);
        if (a) CHECK(verify(once, A, kPart).pass); // the error hit nothing provision wrote
        if (b) CHECK(verify(close, A, kPart).pass);
        if (!a) CHECK(!verify(once, A, kPart).pass);
        // (a failed close may leave intact data, so a false return does not imply FAIL)
    }
    {
        FakeStorage once;
        once.failWriteOnce = 2;
        CHECK(!provision(once, A, Profile::P25, kPart));
        FakeStorage close;
        close.failCloseAt = 1;
        CHECK(!provision(close, A, Profile::P25, kPart));
    }
    // A volume too small for the profile: the write fails, nothing verifies.
    FakeStorage small;
    small.capacity = 100000;
    CHECK(!provision(small, A, Profile::NearFull, kPart));
    CHECK(!verify(small, A, kPart).pass);
    // Re-provision over a good state that fails midway leaves no manifest, so no stale PASS.
    FakeStorage fs;
    CHECK(provision(fs, A, Profile::P25, kPart));
    fs.failWriteAfter = 3;
    CHECK(!provision(fs, A, Profile::P75, kPart));
    fs.failWriteAfter = -1;
    CHECK(!verify(fs, A, kPart).pass);
}

int main(int argc, char **argv) {
    if (argc != 2) { std::fprintf(stderr, "usage: test_core GOLDEN_FILE\n"); return 2; }
    goldenPath = argv[1];
    struct { const char *name; void (*fn)(); } tests[] = {
#define T(n) {#n, n}
        T(test_sha256_and_golden_vectors_match_the_python_mirror),
        T(test_generation_is_deterministic_and_random_access),
        T(test_occupancy_targets_fit_the_partition),
        T(test_provision_then_verify_passes_for_every_profile),
        T(test_boot_counter_and_user_note_do_not_disturb_integrity),
        T(test_the_note_is_user_data_but_keeps_its_header_and_the_volume_has_no_strays),
        T(test_the_fake_lists_one_level_like_the_device),
        T(test_the_fingerprint_tells_states_apart_and_is_reproducible),
        T(test_an_unmounted_volume_is_a_visible_failure),
        T(test_every_generated_file_is_verified_for_every_profile),
        T(test_counter_is_never_invented),
        T(test_verify_detects_corruption_truncation_loss_and_extras),
        T(test_one_apps_state_never_verifies_as_the_others),
        T(test_a_different_partition_size_is_a_different_state),
        T(test_reprovision_replaces_the_previous_state),
        T(test_a_failed_provision_never_leaves_a_state_that_verifies),
    };
    for (auto &t : tests) {
        int before = failures;
        t.fn();
        std::printf("%s %s\n", failures == before ? "ok  " : "FAIL", t.name);
    }
    std::printf("%zu tests, %d checks, %d failures\n", sizeof tests / sizeof tests[0], checks, failures);
    return failures ? 1 : 0;
}
