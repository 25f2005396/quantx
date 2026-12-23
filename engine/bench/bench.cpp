// Measures the matching core alone: one thread, orders already in memory, no network, parsing, risk
// checks or persistence. Emits one JSON object. Order flow is generated before timing starts. Throughput and latency
// are separate passes because timestamping each operation costs about as much as the operation.
#include <x86intrin.h>
#include <chrono>
#include <cstdio>
#include <random>
#include <thread>
#include "qx/order_book.hpp"
#include "qx/spsc_ring.hpp"
using namespace qx;
using Clock = std::chrono::steady_clock;
struct Op { uint8_t kind; Side side; int64_t price, qty; uint32_t ref; };  // kind 0 add, 1 cancel, 2 market

static std::vector<Op> flow(size_t n) {
    std::mt19937_64 g(7);
    std::vector<Op> v; v.reserve(n);
    std::vector<uint32_t> adds;
    std::geometric_distribution<int> dist(0.15);
    double mid = 25'000;
    for (size_t i = 0; i < n; ++i) {
        const int u = int(g() % 100);
        mid += (double(g() % 2001) - 1000) / 20'000;
        const Side s = Side(g() & 1);
        const int64_t q = 1 + int64_t(g() % 100);
        if (u < 52 || adds.size() < 1000) {
            const int64_t off = 1 + dist(g);
            v.push_back({0, s, int64_t(mid) + (s == Side::Buy ? -off : off), q, 0});
            adds.push_back(uint32_t(i));
        } else if (u < 94) {
            const size_t k = g() % adds.size();
            v.push_back({1, s, 0, 0, adds[k]});
            adds[k] = adds.back(); adds.pop_back();
        } else v.push_back({2, s, 0, q, 0});
    }
    return v;
}

struct Runner {
    OrderBook book{0, 50'000, 1 << 20};
    std::vector<OrderId> ids;
    std::vector<Trade> tr;
    uint64_t trades = 0;
    explicit Runner(size_t n) : ids(n) { tr.reserve(4096); }
    void apply(const Op& o, size_t i) {
        if (o.kind == 0) ids[i] = book.submit(o.side, Type::Limit, o.price, o.qty, tr).id;
        else if (o.kind == 1) book.cancel(ids[o.ref]);
        else book.submit(o.side, Type::Market, 0, o.qty, tr);
        trades += tr.size(); tr.clear();
    }
};

int main() {
    const size_t N = 5'000'000;
    const auto ops = flow(N);
    auto secs = [](auto a, auto b) { return std::chrono::duration<double>(b - a).count(); };

    std::vector<double> runs; uint64_t trades = 0; size_t live = 0;
    for (int rep = 0; rep < 9; ++rep) {
        Runner r(N);
        auto t0 = Clock::now();
        for (size_t i = 0; i < N; ++i) r.apply(ops[i], i);
        runs.push_back(N / secs(t0, Clock::now()) / 1e6);
        trades = r.trades; live = r.book.live();
    }

    std::sort(runs.begin(), runs.end());
    size_t idle = 0;  // operations that change nothing: cancels of dead orders, market orders into an empty side
    { Runner r(N);
      for (size_t i = 0; i < N; ++i) {
          const bool dead = ops[i].kind == 1 && !r.book.open_qty(r.ids[ops[i].ref]);
          const uint64_t before = r.trades;
          r.apply(ops[i], i);
          idle += dead || (ops[i].kind == 2 && r.trades == before);
      } }

    auto c0 = Clock::now(); const uint64_t k0 = __rdtsc();
    std::this_thread::sleep_for(std::chrono::milliseconds(200));
    const double ghz = double(__rdtsc() - k0) / secs(c0, Clock::now()) / 1e9;
    std::vector<uint32_t> empty(1'000'000);
    { unsigned aux; for (auto& e : empty) { const uint64_t a = __rdtscp(&aux); e = uint32_t(__rdtscp(&aux) - a); } }
    std::nth_element(empty.begin(), empty.begin() + 500'000, empty.end());
    const double timer = empty[500'000] / ghz;
    std::vector<uint32_t> lat(N);
    { Runner r(N); unsigned aux;
      for (size_t i = 0; i < N; ++i) { const uint64_t a = __rdtscp(&aux); r.apply(ops[i], i); lat[i] = uint32_t(std::min<uint64_t>(__rdtscp(&aux) - a, UINT32_MAX)); } }
    std::sort(lat.begin(), lat.end());
    auto pct = [&](double p) { return lat[size_t(p * double(N - 1))] / ghz; };

    std::vector<double> piped;
    for (int rep = 0; rep < 3; ++rep) {
      Runner r(N); SpscRing<Op> q(1 << 14);
      auto t0 = Clock::now();
      std::jthread gw([&] { for (auto& o : ops) while (!q.push(o)) _mm_pause(); });
      Op o; for (size_t i = 0; i < N; ++i) { while (!q.pop(o)) _mm_pause(); r.apply(o, i); }
      piped.push_back(N / secs(t0, Clock::now()) / 1e6); }
    std::sort(piped.begin(), piped.end());

    std::printf("{\"ops\":%zu,\"trades\":%llu,\"resting_at_end\":%zu,\"throughput_mops\":%.2f,\"throughput_min\":%.2f,\"throughput_max\":%.2f,\"runs\":9,\"idle_share\":%.3f,\"spsc_pipeline_mops\":%.2f,"
                "\"latency_ns\":{\"p50\":%.0f,\"p90\":%.0f,\"p99\":%.0f,\"p999\":%.0f,\"max\":%.0f,\"timer\":%.0f},"
                "\"note\":\"matching core only: median of the runs, one thread, no network, risk checks or persistence; latency includes the timer\"}\n",
                N, (unsigned long long)trades, live, runs[4], runs[0], runs[8], double(idle) / N, piped[1], pct(.5), pct(.9), pct(.99), pct(.999), pct(1), timer);
}
