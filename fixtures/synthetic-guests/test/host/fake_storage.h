// An in-memory Storage with the failures the fixture must detect.
#ifndef FIXTURE_FAKE_STORAGE_H
#define FIXTURE_FAKE_STORAGE_H

#include "fixture_core.h"
#include <map>

class FakeStorage : public fx::Storage {
public:
    std::map<std::string, std::string> files;
    size_t capacity = 0x70000; // bytes of file data the volume accepts (0: no limit)
    long failWriteAfter = -1;  // fail the Nth write call (counted from 0) and every later one; -1: never
    long failWriteOnce = -1;   // fail only the Nth write call (a transient error); -1: never
    long failCloseAt = -1;     // fail the Nth close (a flush error at the end of a file); -1: never

    size_t used() const {
        size_t n = 0;
        for (auto &f : files) n += f.second.size();
        return n;
    }

    std::unique_ptr<fx::Writer> create(const char *path) override {
        files[path] = "";
        return std::unique_ptr<fx::Writer>(new W(*this, path));
    }
    bool read(const char *path, const std::function<void(const uint8_t *, size_t)> &sink) override {
        auto it = files.find(path);
        if (it == files.end()) return false;
        const std::string &s = it->second;
        for (size_t off = 0; off < s.size(); off += 100) // odd chunking on purpose
            sink(reinterpret_cast<const uint8_t *>(s.data()) + off, s.size() - off < 100 ? s.size() - off : 100);
        return true;
    }
    bool exists(const char *path) override { return files.count(path) != 0; }
    bool list(const char *dir, std::vector<std::string> &out) override {
        out.clear();
        std::string prefix = std::string(dir) + "/";
        for (auto &f : files)
            if (f.first.compare(0, prefix.size(), prefix) == 0) out.push_back(f.first);
        return true;
    }
    bool remove(const char *path) override { return files.erase(path) != 0; }

private:
    long writes_ = 0, onceWrites_ = 0, closes_ = 0;
    struct W : fx::Writer {
        FakeStorage &fs;
        std::string path;
        W(FakeStorage &f, const char *p) : fs(f), path(p) {}
        bool write(const uint8_t *d, size_t n) override {
            if (fs.failWriteOnce >= 0 && fs.onceWrites_++ == fs.failWriteOnce) return false;
            if (fs.failWriteAfter >= 0 && fs.writes_++ >= fs.failWriteAfter) return false;
            if (fs.capacity && fs.used() + n > fs.capacity) return false;
            fs.files[path].append(reinterpret_cast<const char *>(d), n);
            return true;
        }
        bool close() override { return !(fs.failCloseAt >= 0 && fs.closes_++ == fs.failCloseAt); }
    };
};

#endif
