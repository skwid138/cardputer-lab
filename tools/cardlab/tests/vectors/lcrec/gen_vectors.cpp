// Emits lcrec record-region test vectors by driving the Launcher fork's own RecordStore (the
// encoder under test in the fork's host suite) on its own FakeFlash. Not part of the cardlab
// test run: the vectors it prints are committed as vectors.json.
//
// Reproduce (read-only use of a Launcher checkout at 09a0674; needs a C++17 compiler):
//   c++ -std=c++17 -DLAUNCHER_LIFECYCLE=1 -I$L/src/lifecycle -I$L/test/host/lifecycle \
//     $L/src/lifecycle/lc_layout.cpp $L/src/lifecycle/lc_record.cpp $L/src/lifecycle/lc_engine.cpp \
//     $L/src/lifecycle/lc_store.cpp $L/src/lifecycle/lc_guard.cpp $L/src/lifecycle/lc_choices.cpp \
//     -I$L/lib/ArduinoJson/src -DARDUINOJSON_ENABLE_PROGMEM=0 gen_vectors.cpp -o gen_vectors
//   ./gen_vectors > vectors.json
#include "fakes.h"
#include "lc_engine.h"
#include "lc_layout.h"
#include "lc_record.h"
#include <cstdio>

long g_budget = -1;
using namespace lc;

static std::string hexs(const uint8_t *p, size_t n) {
    std::string s;
    char b[3];
    for (size_t i = 0; i < n; ++i) { std::snprintf(b, 3, "%02x", p[i]); s += b; }
    return s;
}

static ManagedLayout cardputer() {
    const Policy &p = cardputerAdvPolicy();
    TableEntry t[16];
    for (size_t i = 0; i < p.count; ++i) {
        t[i] = TableEntry{p.regions[i].type, p.regions[i].subtype, p.regions[i].offset, p.regions[i].size, {0}, 0};
        std::memcpy(t[i].label, p.regions[i].label, 17);
    }
    ManagedLayout l;
    resolveLayout(p, t, p.count, l);
    return l;
}

static Digest dig(uint8_t seed) {
    Digest d;
    for (int i = 0; i < 32; ++i) d.b[i] = uint8_t(seed * 17 + i);
    return d;
}

static Record base() {
    Record r;
    clearRecord(r);
    r.nextGen = 7;
    r.slot.state = SlotState::Installed;
    r.slot.app.set("alpha");
    r.slot.image = dig(1);
    r.slot.imageSize = 1234;
    r.data.state = DataState::Owned;
    r.data.owner.set("alpha");
    r.data.format.set("alpha-lfs-1");
    return r;
}

struct Out {
    const char *name, *what;
    RecordLoad load;
    Record rec;
    std::vector<uint8_t> flash;
};

static const char *loadName(RecordLoad l) {
    switch (l) {
        case RecordLoad::Ok: return "ok";
        case RecordLoad::Blank: return "blank";
        case RecordLoad::Corrupt: return "corrupt";
        case RecordLoad::Ambiguous: return "ambiguous";
        case RecordLoad::Foreign: return "foreign";
        default: return "read_error";
    }
}

int main() {
    const ManagedLayout l = cardputer();
    Sha256 h;
    bool ok = false;
    const Digest fp = layoutFingerprint(h, l, ok);
    const uint32_t off = l.record.offset, K = l.recordSectors;
    auto load = [&](const std::vector<uint8_t> &mem, Record &r, const Digest &f) {
        FakeFlash fl(mem.size());
        fl.mem = mem;
        Sha256 hs;
        RecordStore st(fl, hs, off, K, f);
        return st.load(r);
    };
    std::vector<Out> all;
    auto add = [&](const char *name, const char *what, const std::vector<uint8_t> &mem, const Digest &f) {
        Out o{name, what, RecordLoad::ReadError, Record(), mem};
        clearRecord(o.rec);
        o.load = load(mem, o.rec, f);
        all.push_back(o);
    };
    auto fresh = [&](const Digest &f, std::vector<Record> writes, long cut = -1) {
        FakeFlash fl(0x800000);
        Sha256 hs;
        RecordStore st(fl, hs, off, K, f);
        Record r;
        st.load(r);
        for (Record &w : writes) {
            g_budget = &w == &writes.back() ? cut : -1;
            try { st.store(w); } catch (PowerLoss &) {}
        }
        g_budget = -1;
        return fl.mem;
    };

    add("blank", "an erased record region", fresh(fp, {}), fp);
    add("one_record", "one record in sector 0", fresh(fp, {base()}), fp);

    std::vector<Record> ws;
    for (int i = 0; i < 11; ++i) {
        Record r = base();
        r.nextGen = 7 + i;
        if (i >= 3) { r.marks[0].app.set("alpha"); r.marks[0].gen = {3, dig(3)}; }
        if (i >= 6) { r.marks[1].app.set("bravo"); r.marks[1].gen = {5, dig(5)}; }
        if (i == 10) {
            r.op.phase = Phase::Writing;
            r.op.choice = Choice::Restore;
            r.op.target.set("bravo");
            r.op.targetImage = dig(2);
            r.op.targetImageSize = 4321;
            r.op.targetFormat.set("bravo-lfs-1");
            r.op.outgoing.set("alpha");
            r.op.outgoingImage = dig(1);
            r.op.outgoingImageSize = 1234;
            r.op.capture = {4, dig(4)};
            r.op.captureSession = 9;
            r.op.restore = {5, dig(5)};
        }
        ws.push_back(r);
    }
    add("wrapped_ring_pending_restore", "eleven writes wrap the 8-sector ring; seq 11 is in sector 2; an operation is pending",
        fresh(fp, ws), fp);

    {
        std::vector<uint8_t> x = fresh(fp, {base()});
        Record other = base();
        other.slot.app.set("zulu");
        std::vector<uint8_t> y = fresh(fp, {other});
        std::copy(y.begin() + off, y.begin() + off + 0x1000, x.begin() + off + 0x1000); // same seq, other content
        add("ambiguous_same_seq", "two valid copies with seq 1 and different contents", x, fp);
    }
    {
        std::vector<uint8_t> x = fresh(fp, {base()});
        x[off + 100] ^= 1;
        add("single_corrupt_copy_reads_blank",
            "the only written copy has a flipped payload bit; the fork reads a lone bad sector 0 as a cut first write", x, fp);
        Record second = base();
        second.nextGen = 8;
        std::vector<uint8_t> y = fresh(fp, {base(), second});
        y[off + 100] ^= 1;
        y[off + 0x1000 + 100] ^= 1;
        add("corrupt_no_valid_copy", "two written copies, both with a flipped payload bit", y, fp);
    }
    {
        Digest other = fp;
        other.b[0] ^= 1;
        add("foreign_layout", "a valid record written for another layout", fresh(other, {base()}), fp);
    }
    add("first_write_cut", "the first record write cut during programming: still a blank region",
        fresh(fp, {base()}, 1), fp);

    std::printf("{\n  \"generator\": \"gen_vectors.cpp\",\n  \"source\": \"skwid138/Launcher 09a0674a84b82856859f44d492324f05f6150421\",\n");
    std::printf("  \"layout\": \"cardputer-adv\",\n  \"layout_fingerprint\": \"%s\",\n", hexs(fp.b, 32).c_str());
    std::printf("  \"record_offset\": %u,\n  \"ring_sectors\": %u,\n  \"vectors\": [\n", off, K);
    for (size_t i = 0; i < all.size(); ++i) {
        const Out &o = all[i];
        std::printf("    {\n      \"name\": \"%s\",\n      \"description\": \"%s\",\n", o.name, o.what);
        std::printf("      \"fork_load\": \"%s\",\n", loadName(o.load));
        if (o.load == RecordLoad::Ok) {
            std::printf("      \"fork_record\": {\"seq\": %u, \"next_gen\": %u, \"slot_app\": \"%s\", \"data_owner\": \"%s\", \"phase\": %d, \"choice\": %d, \"target\": \"%s\", \"restore_gen\": %u, \"marks\": [",
                        o.rec.seq, o.rec.nextGen, o.rec.slot.app.s, o.rec.data.owner.s, int(o.rec.op.phase), int(o.rec.op.choice),
                        o.rec.op.target.s, o.rec.op.restore.gen);
            bool first = true;
            for (const LatestMark &m : o.rec.marks)
                if (!m.app.empty()) {
                    std::printf("%s{\"app\": \"%s\", \"gen\": %u, \"sha256\": \"%s\"}", first ? "" : ", ", m.app.s, m.gen.gen, hexs(m.gen.sha.b, 32).c_str());
                    first = false;
                }
            std::printf("]},\n");
        }
        std::printf("      \"sectors\": [\n");
        for (uint32_t s = 0; s < K; ++s) {
            const uint8_t *p = o.flash.data() + off + s * 0x1000;
            bool blank = true;
            for (size_t k = 0; k < RecordStore::kBytes && blank; ++k) blank = p[k] == 0xFF;
            std::printf("        \"%s\"%s\n", blank ? "" : hexs(p, RecordStore::kBytes).c_str(), s + 1 < K ? "," : "");
        }
        std::printf("      ]\n    }%s\n", i + 1 < all.size() ? "," : "");
    }
    std::printf("  ]\n}\n");
    return 0;
}
