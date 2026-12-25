// C++ standard library and exceptions through maclayer's libc++ / libc++abi / libunwind.
#include <algorithm>
#include <chrono>
#include <condition_variable>
#include <format>
#include <functional>
#include <iomanip>
#include <iostream>
#include <map>
#include <memory>
#include <mutex>
#include <random>
#include <regex>
#include <sstream>
#include <stdexcept>
#include <string>
#include <thread>
#include <typeinfo>
#include <unordered_map>
#include <vector>

static int failures = 0;
static void check(const char *name, bool ok) {
    std::cout << (ok ? "ok   " : "FAIL ") << name << '\n';
    if (!ok) failures++;
}

struct Base { virtual ~Base() = default; virtual std::string who() const { return "base"; } };
struct Derived : Base { std::string who() const override { return "derived"; } };
struct MyError { int code; };

static int thrower(int depth) {
    std::string keep(64, 'x');   // destructors run while unwinding
    if (depth == 0) throw MyError{42};
    return thrower(depth - 1) + 1;
}

int main() {
    // exceptions: custom type through several frames, std types, rethrow, nested
    try { thrower(5); check("custom exception", false); } catch (const MyError &e) { check("custom exception", e.code == 42); }
    try { throw std::runtime_error("boom"); } catch (const std::exception &e) { check("std::runtime_error caught as exception", std::string(e.what()) == "boom"); }
    try {
        try { throw std::out_of_range("inner"); } catch (...) { throw; }
    } catch (const std::logic_error &e) { check("rethrow keeps the type", std::string(e.what()) == "inner"); }
    int caught = 0;
    try { std::stoi("not a number"); } catch (const std::invalid_argument &) { caught = 1; } catch (...) { caught = 2; }
    check("libc++ throws std::invalid_argument", caught == 1);

    // RTTI
    std::unique_ptr<Base> b = std::make_unique<Derived>();
    check("virtual call and dynamic_cast", b->who() == "derived" && dynamic_cast<Derived *>(b.get()) != nullptr);
    check("typeid", typeid(*b) == typeid(Derived) && std::string(typeid(int).name()) == "i");

    // strings (short and long), containers, algorithms
    std::string s = "hello";
    s += ", world: " + std::to_string(2024) + std::string(40, '!');
    check("std::string", s.size() == 58 && s.substr(0, 5) == "hello" && s.find("world") == 7);
    std::vector<int> v{5, 3, 9, 1, 7};
    std::sort(v.begin(), v.end());
    std::map<std::string, int> m{{"b", 2}, {"a", 1}};
    std::unordered_map<int, std::string> um{{1, "one"}, {2, "two"}};
    check("containers", v.front() == 1 && v.back() == 9 && m.begin()->first == "a" && um.at(2) == "two");

    // streams and formatting
    std::ostringstream os;
    os << std::fixed;
    os.precision(3);
    os << 3.14159 << '|' << std::hex << 255 << '|' << std::setw(4) << std::dec << 7;
    check("ostringstream", os.str() == "3.142|ff|   7");
    std::istringstream is("12 34.5 word");
    int i; double d; std::string w;
    is >> i >> d >> w;
    check("istringstream", i == 12 && d == 34.5 && w == "word");
    check("std::format", std::format("{:>6}|{:.2f}|{}", "ab", 2.0 / 3, 42) == "    ab|0.67|42");

    // threads, mutex, condition variable
    std::mutex mu;
    std::condition_variable cv;
    int total = 0, done = 0;
    std::vector<std::thread> ts;
    for (int t = 0; t < 4; t++)
        ts.emplace_back([&, t] {
            for (int k = 0; k < 1000; k++) { std::lock_guard<std::mutex> g(mu); total += t; }
            { std::lock_guard<std::mutex> g(mu); done++; }
            cv.notify_all();
        });
    { std::unique_lock<std::mutex> lk(mu); cv.wait(lk, [&] { return done == 4; }); }
    for (auto &t : ts) t.join();
    check("std::thread + mutex + condition_variable", total == 6000);

    // regex, function, shared_ptr, chrono, random
    std::smatch match;
    std::string text = "id=abc-123;";
    check("std::regex", std::regex_search(text, match, std::regex("([a-z]+)-([0-9]+)")) && match[2] == "123");
    std::function<int(int)> twice = [](int x) { return 2 * x; };
    auto sp = std::make_shared<int>(21);
    check("function and shared_ptr", twice(*sp) == 42 && sp.use_count() == 1);
    auto t0 = std::chrono::steady_clock::now();
    std::mt19937 rng(7);
    std::uniform_int_distribution<int> dist(1, 6);
    int roll = dist(rng);
    check("chrono and <random>", std::chrono::steady_clock::now() >= t0 && roll >= 1 && roll <= 6);

    std::cout << failures << " failure(s)" << std::endl;
    return failures;
}
