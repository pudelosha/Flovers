#include <cassert>
#include <fstream>
#include <iostream>
#include <string>
#include "FloversValidation.h"

struct Storage {
    bool opens = true, writes = true, corrupt = false;
    int writeCount = 0, closes = 0;
    std::string record = "previous-complete-record";
    bool begin(const char* name, bool readOnly) {
        assert(std::string(name) == "flovers-conf" && !readOnly);
        return opens;
    }
    size_t putString(const char* key, const std::string& value) {
        assert(std::string(key) == "active"); ++writeCount;
        if (!writes) return 0;
        record = corrupt ? "interrupted-or-corrupt-value" : value;
        return value.size();
    }
    void end() { ++closes; }
};

struct IdentityStorage {
    bool opens = true, writes = true, corrupt = false;
    int writeCount = 0, closes = 0;
    std::string identity;
    // Other namespaces model existing pairing, Wi-Fi and pump safety data.
    const std::string wifi = "existing-wifi", binding = "existing-binding", pump = "cooldown-and-receipts";
    bool begin(const char* name, bool readOnly) { assert(std::string(name) == "flovers-factory" && !readOnly); return opens; }
    bool isKey(const char* key) { assert(std::string(key) == "identity"); return !identity.empty(); }
    std::string getString(const char* key, const char*) { assert(std::string(key) == "identity"); return identity; }
    size_t putString(const char* key, const std::string& value) {
        assert(std::string(key) == "identity"); ++writeCount;
        if (!writes) return 0;
        identity = corrupt ? "corrupt" : value;
        return value.size();
    }
    void end() { ++closes; }
};

int main(int argc, char** argv) {
    assert(argc == 2);
    for (double threshold : {0.0, 0.1, 25.5, 30.0, 99.9, 100.0})
        for (int moisture = 0; moisture <= 100; ++moisture)
            assert((moisture < Flovers::pumpThresholdCeiling(threshold)) == (moisture < threshold));
    std::ifstream input(argv[1]); JsonDocument vectors;
    assert(!deserializeJson(vectors, input));
    int count = 0;
    for (JsonObject row : vectors.as<JsonArray>()) {
        bool valid = Flovers::validConfiguration(row["configuration"], row["pump_capable"]);
        if (valid != row["expected"].as<bool>()) {
            std::cerr << "Validation failed: " << row["name"].as<const char*>() << '\n'; return 1;
        }
        ++count;
    }
    const std::string next = "complete-new-record";
    Storage initial;
    assert(Flovers::commitRecord(initial, "flovers-conf", next, [&] { return initial.record == next; }));
    assert(initial.record == next && initial.closes == 1);
    Storage unavailable; unavailable.opens = false;
    assert(!Flovers::commitRecord(unavailable, "flovers-conf", next, [] { return true; }));
    assert(unavailable.writeCount == 0 && unavailable.record == "previous-complete-record");
    Storage failed; failed.writes = false;
    assert(!Flovers::commitRecord(failed, "flovers-conf", next, [] { return true; }));
    assert(failed.record == "previous-complete-record" && failed.closes == 1);
    Storage interrupted; interrupted.corrupt = true;
    assert(!Flovers::commitRecord(interrupted, "flovers-conf", next, [&] { return interrupted.record == next; }));
    assert(interrupted.closes == 1);
    // A false readback result must prevent activation even when the provider reported a successful write.
    Storage readback;
    assert(!Flovers::commitRecord(readback, "flovers-conf", next, [] { return false; }));
    const std::string identity = "personalized-identity";
    IdentityStorage blank;
    assert(Flovers::initializeIdentity(blank, identity, [&] { return blank.identity == identity; }));
    assert(blank.writeCount == 1 && blank.identity == identity && blank.closes == 1);
    assert(Flovers::initializeIdentity(blank, identity, [] { return true; }));
    assert(blank.writeCount == 1); // Same sketch/reboot never rewrites an identity.
    assert(blank.wifi == "existing-wifi" && blank.binding == "existing-binding" && blank.pump == "cooldown-and-receipts");
    for (std::string stored : {std::string("other-board-identity"), std::string("malformed-identity")}) {
        IdentityStorage other; other.identity = stored;
        assert(!Flovers::initializeIdentity(other, identity, [] { return true; }));
        assert(other.identity == stored && other.writeCount == 0);
    }
    IdentityStorage noOpen; noOpen.opens = false;
    assert(!Flovers::initializeIdentity(noOpen, identity, [] { return true; }));
    assert(noOpen.writeCount == 0);
    IdentityStorage noWrite; noWrite.writes = false;
    assert(!Flovers::initializeIdentity(noWrite, identity, [] { return true; }));
    assert(noWrite.identity.empty() && noWrite.closes == 1);
    IdentityStorage badWrite; badWrite.corrupt = true;
    assert(!Flovers::initializeIdentity(badWrite, identity, [&] { return badWrite.identity == identity; }));
    IdentityStorage badReadback;
    assert(!Flovers::initializeIdentity(badReadback, identity, [] { return false; }));
    std::cout << count << " configuration vectors and 5 NVS failure/success checks passed\n";
}
