// Hand-written semantics tests plus a differential fuzz test against an obviously-correct
// std::map/std::list book. Prints one line and exits non-zero on the first failure.
#include <cstdio>
#include <cstdlib>
#include <list>
#include <map>
#include <random>
#include <thread>
#include "qx/order_book.hpp"
#include "qx/spsc_ring.hpp"
using namespace qx;
#define CHECK(c) do { if (!(c)) { std::printf("FAIL %s:%d  %s\n", __FILE__, __LINE__, #c); std::exit(1); } } while (0)

struct Reference {
    struct O { int key; int64_t qty; bool post; };
    std::map<int64_t, std::list<O>> side[2];
    struct T { int maker, taker; int64_t price, qty; };
    std::vector<T> trades;
    int64_t best(int s) { return side[s].empty() ? -1 : s == 0 ? side[0].rbegin()->first : side[1].begin()->first; }
    bool ok(int s, int64_t lim, int64_t p) { return s == 0 ? p <= lim : p >= lim; }
    int64_t available(int s, int64_t lim) {
        int64_t q = 0;
        for (auto& [p, l] : side[1 - s]) if (ok(s, lim, p)) for (auto& o : l) q += o.qty;
        return q;
    }
    int64_t match(int s, int64_t lim, int64_t qty, int key) {
        while (qty > 0) {
            int64_t p = best(1 - s);
            if (p < 0 || !ok(s, lim, p)) break;
            auto& l = side[1 - s][p];
            int64_t q = std::min(qty, l.front().qty);
            trades.push_back({l.front().key, key, p, q});
            qty -= q;
            if ((l.front().qty -= q) == 0) l.pop_front();
            if (l.empty()) side[1 - s].erase(p);
        }
        return qty;
    }
    // Returns side/price/iterator of a live key.
    O* find(int key, int& s, int64_t& price) {
        for (s = 0; s < 2; ++s) for (auto& [p, l] : side[s]) for (auto& o : l) if (o.key == key) { price = p; return &o; }
        return nullptr;
    }
    bool erase(int key, int& s, int64_t& price, int64_t& qty) {
        for (s = 0; s < 2; ++s)
            for (auto& [p, l] : side[s])
                for (auto it = l.begin(); it != l.end(); ++it)
                    if (it->key == key) {
                        price = p; qty = it->qty; l.erase(it);
                        if (l.empty()) side[s].erase(p);
                        return true;
                    }
        return false;
    }
};

static void semantics() {
    std::vector<Trade> t;
    OrderBook b(100, 1000);
    auto a1 = b.submit(Side::Sell, Type::Limit, 110, 5, t);
    auto a2 = b.submit(Side::Sell, Type::Limit, 110, 5, t);
    b.submit(Side::Sell, Type::Limit, 109, 2, t);
    auto r = b.submit(Side::Buy, Type::Limit, 110, 9, t);
    CHECK(r.status == Status::Filled && r.filled == 9 && t.size() == 3);
    CHECK(t[0].price == 109 && t[1].maker == a1.id && t[2].maker == a2.id && t[2].qty == 2);
    CHECK(b.open_qty(a2.id) == 3 && !b.cancel(a1.id));
    // Stale id must not reach the order that reuses its slot.
    auto n = b.submit(Side::Buy, Type::Limit, 105, 7, t);
    CHECK(b.cancel(n.id) && !b.cancel(n.id));
    auto m = b.submit(Side::Buy, Type::Limit, 105, 7, t);
    CHECK(uint32_t(m.id) == uint32_t(n.id) && m.id != n.id && !b.cancel(n.id) && b.open_qty(m.id) == 7);
    CHECK(b.submit(Side::Buy, Type::PostOnly, 110, 1, t).status == Status::Rejected);
    CHECK(b.submit(Side::Buy, Type::FOK, 110, 4, t).status == Status::Cancelled && b.open_qty(a2.id) == 3);
    auto i = b.submit(Side::Buy, Type::IOC, 110, 4, t);
    CHECK(i.status == Status::Cancelled && i.filled == 3 && b.best(Side::Sell) == -1);
    CHECK(b.submit(Side::Buy, Type::Limit, 99, 1, t).status == Status::Rejected);
    CHECK(b.submit(Side::Buy, Type::Limit, 1100, 1, t).status == Status::Rejected);
    CHECK(b.submit(Side::Buy, Type::Market, 0, 1, t).status == Status::Cancelled);
    // Priority: shrink keeps the queue place, growth loses it.
    OrderBook q(0, 64); t.clear();
    auto x = q.submit(Side::Buy, Type::Limit, 10, 5, t), y = q.submit(Side::Buy, Type::Limit, 10, 5, t);
    q.modify(x.id, 10, 4, t);
    q.submit(Side::Sell, Type::Market, 0, 1, t);
    CHECK(t.back().maker == x.id);
    q.modify(x.id, 10, 9, t);
    q.submit(Side::Sell, Type::Market, 0, 1, t);
    CHECK(t.back().maker == y.id);
    // Post-only survives a modify: it may move, but never trade on arrival.
    OrderBook p(0, 64); t.clear();
    auto ask = p.submit(Side::Sell, Type::Limit, 20, 5, t), po = p.submit(Side::Buy, Type::PostOnly, 10, 5, t);
    CHECK(p.modify(po.id, 20, 5, t).status == Status::Rejected && t.empty());
    CHECK(p.open_qty(po.id) == 5 && p.best(Side::Buy) == 10 && p.open_qty(ask.id) == 5);
    CHECK(p.modify(po.id, 19, 8, t).status == Status::Resting && p.best(Side::Buy) == 19 && t.empty());
    CHECK(p.cancel(po.id));
    auto plain = p.submit(Side::Buy, Type::Limit, 10, 5, t);  // reuses the slot; the flag must not stick
    CHECK(uint32_t(plain.id) == uint32_t(po.id) && p.modify(plain.id, 20, 5, t).status == Status::Filled);
    // Limits that keep totals and the empty marker unambiguous.
    CHECK(p.submit(Side::Buy, Type::Limit, 5, INT64_MAX, t).status == Status::Rejected);
    auto big = p.submit(Side::Buy, Type::Limit, 5, OrderBook::kMaxQty, t);
    CHECK(big.status == Status::Resting && p.modify(big.id, 5, OrderBook::kMaxQty + 1, t).status == Status::Rejected);
    bool threw = false;
    try { OrderBook bad(-50, 100); } catch (const std::invalid_argument&) { threw = true; }
    CHECK(threw);
}

static void fuzz(uint32_t seed, int ops, int64_t base, int levels, int spread) {
    std::mt19937 g(seed);
    auto rnd = [&](int64_t lo, int64_t hi) { return std::uniform_int_distribution<int64_t>(lo, hi)(g); };
    OrderBook b(base, levels, 16);
    Reference ref;
    std::vector<Trade> tr;
    std::vector<OrderId> ids;             // key -> engine id
    std::map<OrderId, int> key_of;
    const int64_t mid = base + levels / 2;
    size_t seen = 0;
    for (int k = 0; k < ops; ++k) {
        const int op = int(rnd(0, 99));
        if (op < 62 || ids.empty()) {
            const int s = int(rnd(0, 1));
            const Type ty = op < 46 ? Type::Limit : op < 50 ? Type::Market : op < 54 ? Type::IOC : op < 58 ? Type::FOK : Type::PostOnly;
            const int64_t p = std::clamp(mid + rnd(-spread, spread), base, base + levels - 1), qty = rnd(1, 50);
            const int key = int(ids.size());
            const int64_t lim = ty == Type::Market ? (s == 0 ? base + levels - 1 : base) : p;
            auto r = b.submit(Side(s), ty, p, qty, tr);
            ids.push_back(r.id);
            if (r.id) key_of[r.id] = key;
            const bool cross = ref.available(s, lim) > 0;
            if (ty == Type::PostOnly && cross) CHECK(r.status == Status::Rejected);
            else if (ty == Type::FOK && ref.available(s, lim) < qty) CHECK(r.status == Status::Cancelled && r.filled == 0);
            else {
                const int64_t left = ref.match(s, lim, qty, key);
                CHECK(r.filled == qty - left);
                if (left && (ty == Type::Limit || ty == Type::PostOnly)) { ref.side[s][p].push_back({key, left, ty == Type::PostOnly}); CHECK(r.resting == left); }
            }
        } else {
            const int key = int(rnd(std::max<int64_t>(0, int64_t(ids.size()) - 400), int64_t(ids.size()) - 1));
            int s = 0; int64_t p = 0, q = 0;
            Reference::O* o = ref.find(key, s, p);
            const bool live = o != nullptr, post = live && o->post;
            if (live) q = o->qty;
            if (op < 88) { CHECK(b.cancel(ids[key]) == live); if (live) ref.erase(key, s, p, q); }
            else {
                const int64_t np = rnd(0, 2) ? std::clamp(mid + rnd(-spread, spread), base, base + levels - 1) : p;
                const int64_t nq = rnd(1, 50);
                if (!live) { CHECK(b.modify(ids[key], mid, nq, tr).status == Status::Rejected); continue; }
                auto r = b.modify(ids[key], np, nq, tr);
                if (np == p && nq <= q) {
                    CHECK(r.resting == nq);
                    o->qty = nq;  // keeps its place in the queue, which later trades verify
                } else if (post && ref.available(s, np) > 0) {
                    CHECK(r.status == Status::Rejected && b.open_qty(ids[key]) == q);
                } else {
                    ref.erase(key, s, p, q);
                    const int64_t left = ref.match(s, np, nq, key);
                    CHECK(r.resting == left);
                    if (left) ref.side[s][np].push_back({key, left, post});
                }
            }
        }
        CHECK(tr.size() == ref.trades.size());
        for (; seen < tr.size(); ++seen) {
            auto& e = tr[seen]; auto& f = ref.trades[seen];
            CHECK(e.price == f.price && e.qty == f.qty && key_of.at(e.maker) == f.maker && e.seq == seen + 1);
            CHECK(key_of.at(e.taker) == f.taker);
        }
        CHECK(b.best(Side::Buy) == ref.best(0) && b.best(Side::Sell) == ref.best(1));
        if (k % 64 == 0) {
            size_t live = 0;
            for (int s = 0; s < 2; ++s) {
                std::vector<LevelView> v(size_t(levels) < 4096 ? levels : 4096);
                int n = b.depth(Side(s), v.data(), int(v.size()));
                CHECK(n == int(ref.side[s].size()));
                auto cmp = [&](auto it, auto end) {
                    for (int i = 0; it != end; ++it, ++i) {
                        int64_t q = 0; for (auto& o : it->second) q += o.qty;
                        CHECK(v[i].price == it->first && v[i].qty == q && v[i].orders == int64_t(it->second.size()));
                        live += it->second.size();
                    }
                };
                if (s == 0) cmp(ref.side[0].rbegin(), ref.side[0].rend()); else cmp(ref.side[1].begin(), ref.side[1].end());
            }
            CHECK(live == b.live());
        }
    }
}

static void ring() {
    SpscRing<uint64_t> q(1024);
    constexpr uint64_t N = 2'000'000;
    std::jthread p([&] { for (uint64_t i = 0; i < N; ++i) while (!q.push(i)) std::this_thread::yield(); });
    for (uint64_t i = 0, v; i < N; ++i) { while (!q.pop(v)) std::this_thread::yield(); CHECK(v == i); }
}

int main() {
    semantics();
    for (uint32_t s = 1; s <= 6; ++s) fuzz(s, 40'000, 1000, 200, 12);
    for (uint32_t s = 1; s <= 4; ++s) fuzz(100 + s, 15'000, 50, 200'000, 60'000);  // exercises all bitmap levels
    ring();
    std::puts("engine tests passed: semantics, 300000-op differential fuzz, SPSC ring");
}
