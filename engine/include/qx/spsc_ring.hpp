// Bounded lock-free single-producer/single-consumer queue: the hand-off between a gateway
// thread and the matching thread. Each side caches the other's index so the shared cache line
// is only touched when the queue looks full (producer) or empty (consumer).
#pragma once
#include <atomic>
#include <bit>
#include <cstddef>
#include <stdexcept>
#include <vector>

namespace qx {
template <class T>
class SpscRing {
  public:
    explicit SpscRing(size_t capacity) : buf_(capacity), mask_(capacity - 1) {
        if (!std::has_single_bit(capacity)) throw std::invalid_argument("capacity must be a power of two");
    }
    bool push(const T& v) {
        const size_t h = head_.load(std::memory_order_relaxed);
        if (h - tail_seen_ == buf_.size()) {
            tail_seen_ = tail_.load(std::memory_order_acquire);
            if (h - tail_seen_ == buf_.size()) return false;
        }
        buf_[h & mask_] = v;
        head_.store(h + 1, std::memory_order_release);
        return true;
    }
    bool pop(T& v) {
        const size_t t = tail_.load(std::memory_order_relaxed);
        if (t == head_seen_) {
            head_seen_ = head_.load(std::memory_order_acquire);
            if (t == head_seen_) return false;
        }
        v = buf_[t & mask_];
        tail_.store(t + 1, std::memory_order_release);
        return true;
    }

  private:
    std::vector<T> buf_;
    const size_t mask_;
    alignas(64) std::atomic<size_t> head_{0};
    size_t tail_seen_ = 0;
    alignas(64) std::atomic<size_t> tail_{0};
    size_t head_seen_ = 0;
};
}  // namespace qx
