// Independent audit of the matching engine: naive reference book, edge cases, and benchmark dissection.
#include <x86intrin.h>
#include <algorithm>
#include <chrono>
#include <cstdio>
#include <random>
#include <unordered_map>
#include <vector>
#define main bench_main
#include "../engine/bench/bench.cpp"
#undef main
#include "windows_pin.hpp"
struct N { uint64_t id; int s; int64_t p, q; uint64_t t; };           // flat list, best order found by scanning
struct Naive {
    std::vector<N> v; uint64_t clk = 0; std::vector<std::array<int64_t, 4>> tr;
    int64_t match(int s, int64_t lim, int64_t q, uint64_t id) {
        while (q > 0) { int b = -1;
            for (int i = 0; i < (int)v.size(); ++i) if (v[i].s != s && (s == 0 ? v[i].p <= lim : v[i].p >= lim))
                if (b < 0 || (s == 0 ? v[i].p < v[b].p : v[i].p > v[b].p) || (v[i].p == v[b].p && v[i].t < v[b].t)) b = i;
            if (b < 0) break;
            int64_t k = std::min(q, v[b].q); tr.push_back({(int64_t)v[b].id, (int64_t)id, v[b].p, k}); q -= k; if (!(v[b].q -= k)) v.erase(v.begin() + b); }
        return q; }
    int find(uint64_t id) { for (int i = 0; i < (int)v.size(); ++i) if (v[i].id == id) return i; return -1; }
};
#define REQ(c, m) do { if (!(c)) { printf("MISMATCH %s op %d seed %d\n", m, k, seed); return false; } } while (0)
static bool fuzz2(int seed, int ops) {
    std::mt19937 g(seed); auto R = [&](int a, int b) { return int(a + g() % (b - a + 1)); };
    OrderBook b(1000, 100, 4); Naive n; std::vector<Trade> t; std::vector<uint64_t> ids; size_t seen = 0; int64_t in = 0, traded = 0, gone = 0;
    for (int k = 0; k < ops; ++k) { int o = R(0, 99); 
        if (o < 60 || ids.empty()) { int s = R(0, 1), ty = R(0, 4); int64_t p = R(1035, 1065), q = R(1, 30), lim = ty == 1 ? (s ? 1000 : 1099) : p, av = 0; bool x = false;
            for (auto& e : n.v) if (e.s != s && (s == 0 ? e.p <= lim : e.p >= lim)) { av += e.q; x = true; }
            auto r = b.submit(Side(s), Type(ty), p, q, t); ids.push_back(r.id);
            if (ty == 4 && x) { REQ(r.status == Status::Rejected, "postonly"); } else if (ty == 3 && av < q) { REQ(r.filled == 0 && r.status == Status::Cancelled, "fok"); }
            else { int64_t l = n.match(s, lim, q, r.id); in += q; REQ(r.filled == q - l, "filled"); if (l && (ty == 0 || ty == 4)) n.v.push_back({r.id, s, p, l, ++n.clk}); else gone += l; REQ(r.status == (l == 0 ? Status::Filled : (ty == 0 || ty == 4) ? Status::Resting : Status::Cancelled), "status"); } }
        else { uint64_t id = ids[R(std::max(0, (int)ids.size() - 150), (int)ids.size() - 1)]; int i = id ? n.find(id) : -1;
            if (o < 75) { REQ(b.cancel(id) == (i >= 0), "cancel"); if (i >= 0) { gone += n.v[i].q; n.v.erase(n.v.begin() + i); } }
            else { int64_t p = i >= 0 && R(0, 1) ? n.v[i].p : R(1035, 1065), q = R(1, 30); auto r = b.modify(id, p, q, t);
                if (i < 0) REQ(r.status == Status::Rejected, "modify dead");
                else if (p == n.v[i].p && q <= n.v[i].q) { gone += n.v[i].q - q; n.v[i].q = q; REQ(r.resting == q, "shrink"); }  // stays in the queue, unlike the project's fuzz
                else { N e = n.v[i]; n.v.erase(n.v.begin() + i); in += q - e.q; int64_t l = n.match(e.s, p, q, id); REQ(r.resting == l, "modify"); if (l) n.v.push_back({id, e.s, p, l, ++n.clk}); } } }
        REQ(t.size() == n.tr.size(), "trade count");
        for (; seen < t.size(); ++seen) { auto& a = t[seen]; auto& c = n.tr[seen]; REQ((int64_t)a.maker == c[0] && (int64_t)a.taker == c[1] && a.price == c[2] && a.qty == c[3], "trade"); traded += a.qty; }
        int64_t rest = 0; for (auto& e : n.v) { rest += e.q; if (k % 16 == 0) REQ(b.open_qty(e.id) == e.q, "open qty"); }
        REQ(b.live() == n.v.size() && in - gone - rest == 2 * traded, "conservation"); int64_t bb = b.best(Side::Buy), ba = b.best(Side::Sell); REQ(bb < 0 || ba < 0 || bb < ba, "crossed book"); }
    return true; }
int main(int argc, char**) {
    setvbuf(stdout, nullptr, _IONBF, 0); int ok = 0; for (int s = 1; s <= 40; ++s) ok += fuzz2(s, 10000); printf("independent fuzz: %d of 40 runs agree (400,000 operations, shrunk orders left in the queue)\n", ok);
    std::vector<Trade> t; { OrderBook b(100, 100); b.submit(Side::Sell, Type::Limit, 150, 5, t); auto r = b.submit(Side::Buy, Type::PostOnly, 140, 5, t); auto m = b.modify(r.id, 150, 5, t); printf("post-only order modified to a crossing price: trades %zu, filled %lld (0 expected)\n", t.size(), (long long)m.filled); }
    { t.clear(); OrderBook b(-50, 100); b.submit(Side::Buy, Type::Limit, -1, 5, t); printf("negative band: best bid -1 with an order resting reads %lld, same as 'empty'\n", (long long)b.best(Side::Buy)); }
    { t.clear(); OrderBook b(0, 10); b.submit(Side::Buy, Type::Limit, 5, INT64_MAX, t); b.submit(Side::Buy, Type::Limit, 5, INT64_MAX, t); LevelView v; b.depth(Side::Buy, &v, 1); auto r = b.submit(Side::Sell, Type::FOK, 5, 10, t); printf("two maximum-size orders: level quantity %lld, fill-or-kill for 10 status %d (1 = filled, the right answer; 2 = cancelled)\n", (long long)v.qty, (int)r.status); }
    { t.clear(); OrderBook b(0, 10); b.submit(Side::Sell, Type::Limit, 5, 5, t); b.submit(Side::Buy, Type::Limit, 5, 5, t); printf("no participant id: a firm can trade with itself (%zu trade)\n", t.size()); }
    if (argc > 1) return 0;
    printf("pinned to one core: %d\n", pin()); const size_t M = 5'000'000; auto ops = flow(M);
    { Runner r(M); size_t dead = 0, canc = 0, mk = 0, un = 0, cross = 0; for (size_t i = 0; i < M; ++i) { auto& o = ops[i]; if (o.kind == 1) { ++canc; dead += !r.book.open_qty(r.ids[o.ref]); } size_t b4 = r.trades; r.apply(o, i); if (o.kind == 2) { ++mk; un += r.trades == b4; } if (o.kind == 0) cross += r.trades != b4; }
      printf("flow: cancels %.1f%% of operations, of which already dead %.1f%%; so %.1f%% of all operations do nothing. market %.1f%%, crossing limits %.1f%%, book at end %zu\n", 100. * canc / M, 100. * dead / canc, 100. * (dead + un) / M, 100. * mk / M, 100. * cross / M, r.book.live()); }
    std::vector<double> th, live; for (int rep = 0; rep < 9; ++rep) { Runner r(M); auto a = Clock::now(); for (size_t i = 0; i < M; ++i) r.apply(ops[i], i); th.push_back(M / std::chrono::duration<double>(Clock::now() - a).count() / 1e6); }
    std::vector<Op> lo; std::vector<uint32_t> map(M, 0); { Runner r(M); for (size_t i = 0; i < M; ++i) { auto o = ops[i]; bool d = o.kind == 1 && !r.book.open_qty(r.ids[o.ref]); r.apply(o, i); if (d) continue; if (o.kind == 1) o.ref = map[o.ref]; else map[i] = (uint32_t)lo.size(); lo.push_back(o); } }
    for (int rep = 0; rep < 9; ++rep) { Runner r(lo.size()); auto a = Clock::now(); for (size_t i = 0; i < lo.size(); ++i) r.apply(lo[i], i); live.push_back(lo.size() / std::chrono::duration<double>(Clock::now() - a).count() / 1e6); }
    std::sort(th.begin(), th.end()); std::sort(live.begin(), live.end()); printf("throughput, 9 runs, million operations a second: min %.1f median %.1f max %.1f; without dead cancels: min %.1f median %.1f max %.1f\n", th[0], th[4], th[8], live[0], live[4], live[8]);
    auto c0 = Clock::now(); auto k0 = __rdtsc(); while (Clock::now() - c0 < std::chrono::milliseconds(200)); double ghz = double(__rdtsc() - k0) / std::chrono::duration<double>(Clock::now() - c0).count() / 1e9; unsigned x;
    std::vector<uint32_t> e(1000000); for (auto& q : e) { auto a = __rdtscp(&x); q = uint32_t(__rdtscp(&x) - a); } std::sort(e.begin(), e.end()); printf("timer: %.2f GHz, empty measurement p50 %.0f ns, p99 %.0f ns\n", ghz, e[500000] / ghz, e[990000] / ghz);
    std::vector<uint32_t> l[3]; { Runner r(lo.size()); for (size_t i = 0; i < lo.size(); ++i) { auto a = __rdtscp(&x); r.apply(lo[i], i); l[lo[i].kind].push_back(uint32_t(std::min<uint64_t>(__rdtscp(&x) - a, UINT32_MAX))); } }
    const char* nm[] = {"limit", "live cancel", "market"}; for (int k = 0; k < 3; ++k) { std::sort(l[k].begin(), l[k].end()); auto q = [&](double p) { return l[k][size_t(p * (l[k].size() - 1))] / ghz; }; printf("  %-12s n=%zu ns, timer included: p50 %.0f p90 %.0f p99 %.0f p99.9 %.0f p99.99 %.0f max %.0f\n", nm[k], l[k].size(), q(.5), q(.9), q(.99), q(.999), q(.9999), q(1)); }
}
