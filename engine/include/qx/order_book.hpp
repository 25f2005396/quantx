// Single-instrument limit order book with strict price-time priority.
//
// Layout: prices are integer ticks inside a fixed band, so a price level is an array slot and
// needs no search. Orders live in a pooled array and are chained per level with intrusive
// indices, giving O(1) insert, cancel and fill. A three-level 64-ary bitmap per side finds the
// best or next occupied level in a constant number of word operations. After the pool reaches
// its high-water mark no call allocates (apart from growth of the caller's trade vector).
//
// Orders carry no participant, so there is no self-trade prevention: a gateway that knows who sent
// each order has to provide it.
//
// The book is deliberately single-writer. Concurrency belongs at the edge (see spsc_ring.hpp):
// matching has to be a total order, so locking inside the book would only add latency.
#pragma once
#include <algorithm>
#include <array>
#include <bit>
#include <cstdint>
#include <stdexcept>
#include <vector>

namespace qx {

enum class Side : uint8_t { Buy = 0, Sell = 1 };
enum class Type : uint8_t { Limit = 0, Market = 1, IOC = 2, FOK = 3, PostOnly = 4 };
enum class Status : int32_t { Resting = 0, Filled = 1, Cancelled = 2, Rejected = 3 };

using OrderId = uint64_t;  // generation << 32 | pool slot; stale ids are detected, never aliased

struct Trade {
    uint64_t seq;
    OrderId maker, taker;
    int64_t price, qty;
    int32_t taker_side, pad;
};

struct Result {
    OrderId id;
    int64_t filled, resting;
    Status status;
};

struct LevelView { int64_t price, qty, orders; };

class LevelBitmap {
  public:
    static constexpr int kMax = 64 * 64 * 64;
    explicit LevelBitmap(int n) : l0_((n + 63) / 64), l1_((n + 4095) / 4096) {}
    void set(int i) {
        l0_[i >> 6] |= bit(i);
        l1_[i >> 12] |= bit(i >> 6);
        l2_ |= bit(i >> 12);
    }
    void clear(int i) {
        if ((l0_[i >> 6] &= ~bit(i)) == 0)
            if ((l1_[i >> 12] &= ~bit(i >> 6)) == 0) l2_ &= ~bit(i >> 12);
    }
    int lowest() const {
        if (!l2_) return -1;
        int a = std::countr_zero(l2_);
        int b = a << 6 | std::countr_zero(l1_[a]);
        return b << 6 | std::countr_zero(l0_[b]);
    }
    int highest() const {
        if (!l2_) return -1;
        int a = top(l2_);
        int b = a << 6 | top(l1_[a]);
        return b << 6 | top(l0_[b]);
    }
    int above(int i) const {  // lowest occupied index > i
        if (uint64_t m = l0_[i >> 6] & gt(i)) return (i >> 6) << 6 | std::countr_zero(m);
        int w = i >> 6;
        if (uint64_t m = l1_[w >> 6] & gt(w)) {
            int b = (w >> 6) << 6 | std::countr_zero(m);
            return b << 6 | std::countr_zero(l0_[b]);
        }
        int v = w >> 6;
        if (uint64_t m = l2_ & gt(v)) {
            int a = std::countr_zero(m);
            int b = a << 6 | std::countr_zero(l1_[a]);
            return b << 6 | std::countr_zero(l0_[b]);
        }
        return -1;
    }
    int below(int i) const {  // highest occupied index < i
        if (uint64_t m = l0_[i >> 6] & lt(i)) return (i >> 6) << 6 | top(m);
        int w = i >> 6;
        if (uint64_t m = l1_[w >> 6] & lt(w)) {
            int b = (w >> 6) << 6 | top(m);
            return b << 6 | top(l0_[b]);
        }
        int v = w >> 6;
        if (uint64_t m = l2_ & lt(v)) {
            int a = top(m);
            int b = a << 6 | top(l1_[a]);
            return b << 6 | top(l0_[b]);
        }
        return -1;
    }

  private:
    static uint64_t bit(int i) { return 1ULL << (i & 63); }
    static uint64_t lt(int i) { return bit(i) - 1; }
    static uint64_t gt(int i) { return ~(lt(i) | bit(i)); }
    static int top(uint64_t w) { return 63 - std::countl_zero(w); }
    std::vector<uint64_t> l0_, l1_;
    uint64_t l2_ = 0;
};

class OrderBook {
  public:
    // Larger orders are rejected. Nine million orders of this size still fit in a level's 64-bit total.
    static constexpr int64_t kMaxQty = 1'000'000'000'000;

    // Accepts prices in [min_price, min_price + levels). The band plays the role of an
    // exchange's daily price band: orders outside it are rejected.
    // Prices cannot be negative, because best() uses -1 to mean "empty".
    OrderBook(int64_t min_price, int levels, size_t reserve = 1 << 16)
        : base_(check_base(min_price)), n_(check(levels)), levels_(n_), occupied_{LevelBitmap(n_), LevelBitmap(n_)} {
        pool_.reserve(reserve);
    }

    Result submit(Side side, Type type, int64_t price, int64_t qty, std::vector<Trade>& out) {
        const bool market = type == Type::Market;
        if (qty <= 0 || qty > kMaxQty || (!market && (price < base_ || price >= base_ + n_)))
            return {0, 0, 0, Status::Rejected};
        const int limit = market ? (side == Side::Buy ? n_ - 1 : 0) : int(price - base_);
        if (type == Type::PostOnly && crosses(side, limit)) return {0, 0, 0, Status::Rejected};
        if (type == Type::FOK && !fillable(side, limit, qty)) return {0, 0, 0, Status::Cancelled};

        const uint32_t slot = allocate();
        const OrderId id = id_of(slot);
        const int64_t left = match(side, limit, qty, id, out);
        const int64_t filled = qty - left;
        if (left > 0 && (type == Type::Limit || type == Type::PostOnly)) {
            pool_[slot].post_only = type == Type::PostOnly;
            rest(slot, side, limit, left);
            return {id, filled, left, Status::Resting};
        }
        release(slot);
        return {id, filled, 0, left == 0 ? Status::Filled : Status::Cancelled};
    }

    bool cancel(OrderId id) {
        const uint32_t slot = find(id);
        if (slot == kNil) return false;
        unlink(slot);
        release(slot);
        return true;
    }

    // Reducing quantity at the same price keeps queue position. A new price or a larger
    // quantity re-enters the matcher as a fresh arrival under the same id. A post-only order never
    // takes liquidity: a change that would make it trade is rejected and the order stays as it was.
    Result modify(OrderId id, int64_t price, int64_t qty, std::vector<Trade>& out) {
        const uint32_t slot = find(id);
        if (slot == kNil || qty <= 0 || qty > kMaxQty || price < base_ || price >= base_ + n_)
            return {id, 0, 0, Status::Rejected};
        Order& o = pool_[slot];
        const int level = int(price - base_);
        if (level == o.level && qty <= o.qty) {
            levels_[level].qty -= o.qty - qty;
            o.qty = qty;
            return {id, 0, qty, Status::Resting};
        }
        const Side side = o.side;
        if (o.post_only && crosses(side, level)) return {id, 0, 0, Status::Rejected};
        unlink(slot);
        const int64_t left = match(side, level, qty, id, out);
        if (left > 0) {
            rest(slot, side, level, left);
            return {id, qty - left, left, Status::Resting};
        }
        release(slot);
        return {id, qty, 0, Status::Filled};
    }

    // -1 when that side is empty. Prices are absolute ticks.
    int64_t best(Side s) const {
        const int i = best_level(s);
        return i < 0 ? -1 : base_ + i;
    }
    int depth(Side s, LevelView* out, int max) const {
        int k = 0;
        for (int i = best_level(s); i >= 0 && k < max; i = worse(s, i))
            out[k++] = {base_ + i, levels_[i].qty, levels_[i].count};
        return k;
    }
    int64_t open_qty(OrderId id) const {
        const uint32_t s = find(id);
        return s == kNil ? 0 : pool_[s].qty;
    }
    size_t live() const { return live_; }

  private:
    static constexpr uint32_t kNil = UINT32_MAX;
    struct Order {
        int64_t qty = 0;
        uint32_t prev = kNil, next = kNil, gen = 1;
        int32_t level = -1;  // -1: not resting
        Side side = Side::Buy;
        bool post_only = false;
    };
    struct Level {
        int64_t qty = 0;
        uint32_t head = kNil, tail = kNil, count = 0;
    };

    static int64_t check_base(int64_t p) {
        if (p < 0 || p > INT64_MAX / 2) throw std::invalid_argument("lowest price out of range");
        return p;
    }
    static int check(int n) {
        if (n <= 0 || n > LevelBitmap::kMax) throw std::invalid_argument("levels out of range");
        return n;
    }
    OrderId id_of(uint32_t s) const { return OrderId(pool_[s].gen) << 32 | s; }
    uint32_t find(OrderId id) const {
        const uint32_t s = uint32_t(id);
        return s < pool_.size() && pool_[s].gen == uint32_t(id >> 32) && pool_[s].level >= 0 ? s : kNil;
    }
    const LevelBitmap& map(Side s) const { return occupied_[size_t(s)]; }
    int best_level(Side s) const { return s == Side::Buy ? map(s).highest() : map(s).lowest(); }
    int worse(Side s, int i) const { return s == Side::Buy ? map(s).below(i) : map(s).above(i); }
    static Side opposite(Side s) { return s == Side::Buy ? Side::Sell : Side::Buy; }
    static bool acceptable(Side taker, int limit, int level) {
        return taker == Side::Buy ? level <= limit : level >= limit;
    }
    bool crosses(Side s, int limit) const {
        const int b = best_level(opposite(s));
        return b >= 0 && acceptable(s, limit, b);
    }
    bool fillable(Side s, int limit, int64_t qty) const {
        const Side o = opposite(s);
        for (int i = best_level(o); i >= 0 && acceptable(s, limit, i); i = worse(o, i))
            if ((qty -= levels_[i].qty) <= 0) return true;
        return false;
    }
    uint32_t allocate() {
        if (free_ != kNil) {
            const uint32_t s = free_;
            free_ = pool_[s].next;
            return s;
        }
        pool_.emplace_back();
        return uint32_t(pool_.size() - 1);
    }
    void release(uint32_t s) {
        Order& o = pool_[s];
        ++o.gen;
        o.level = -1;
        o.next = free_;
        free_ = s;
    }
    void rest(uint32_t s, Side side, int level, int64_t qty) {
        Order& o = pool_[s];
        Level& l = levels_[level];
        o.qty = qty; o.side = side; o.level = level; o.prev = l.tail; o.next = kNil;
        if (l.tail == kNil) { l.head = s; occupied_[size_t(side)].set(level); }
        else pool_[l.tail].next = s;
        l.tail = s;
        l.qty += qty;
        ++l.count; ++live_;
    }
    void unlink(uint32_t s) {
        Order& o = pool_[s];
        Level& l = levels_[o.level];
        (o.prev == kNil ? l.head : pool_[o.prev].next) = o.next;
        (o.next == kNil ? l.tail : pool_[o.next].prev) = o.prev;
        l.qty -= o.qty;
        --live_;
        if (--l.count == 0) occupied_[size_t(o.side)].clear(o.level);
    }
    int64_t match(Side side, int limit, int64_t left, OrderId taker, std::vector<Trade>& out) {
        const Side opp = opposite(side);
        while (left > 0) {
            const int lv = best_level(opp);
            if (lv < 0 || !acceptable(side, limit, lv)) break;
            Level& l = levels_[lv];
            while (left > 0 && l.head != kNil) {
                const uint32_t m = l.head;
                Order& maker = pool_[m];
                const int64_t q = std::min(left, maker.qty);
                out.push_back({++seq_, id_of(m), taker, base_ + lv, q, int32_t(side), 0});
                left -= q;
                if (q == maker.qty) { unlink(m); release(m); }
                else { maker.qty -= q; l.qty -= q; }
            }
        }
        return left;
    }

    int64_t base_;
    int n_;
    std::vector<Level> levels_;
    std::array<LevelBitmap, 2> occupied_;
    std::vector<Order> pool_;
    uint32_t free_ = kNil;
    uint64_t seq_ = 0;
    size_t live_ = 0;
};

}  // namespace qx
