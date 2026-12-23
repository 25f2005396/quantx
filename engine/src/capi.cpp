// Flat C ABI used by quantx/engine.py through ctypes. No C++ exception crosses this boundary.
#include <cstring>
#include "qx/order_book.hpp"
#ifdef _WIN32
#define QX_API extern "C" __declspec(dllexport)
#else
#define QX_API extern "C" __attribute__((visibility("default")))
#endif

struct Handle {
    qx::OrderBook book;
    std::vector<qx::Trade> trades;  // executions since the last qx_take_trades
};

QX_API Handle* qx_create(int64_t min_price, int32_t levels) try {
    return new Handle{qx::OrderBook(min_price, levels), {}};
} catch (...) { return nullptr; }
QX_API void qx_destroy(Handle* h) { delete h; }

QX_API int32_t qx_submit(Handle* h, int32_t side, int32_t type, int64_t price, int64_t qty, qx::Result* out) try {
    if (side < 0 || side > 1 || type < 0 || type > 4) return -1;
    *out = h->book.submit(qx::Side(side), qx::Type(type), price, qty, h->trades);
    return 0;
} catch (...) { return -1; }
QX_API int32_t qx_modify(Handle* h, uint64_t id, int64_t price, int64_t qty, qx::Result* out) try {
    *out = h->book.modify(id, price, qty, h->trades);
    return 0;
} catch (...) { return -1; }
QX_API int32_t qx_cancel(Handle* h, uint64_t id) { return h->book.cancel(id); }
QX_API int64_t qx_best(Handle* h, int32_t side) { return h->book.best(qx::Side(side)); }
QX_API int64_t qx_open_qty(Handle* h, uint64_t id) { return h->book.open_qty(id); }
QX_API int64_t qx_live(Handle* h) { return int64_t(h->book.live()); }
QX_API int32_t qx_depth(Handle* h, int32_t side, qx::LevelView* out, int32_t max) {
    return h->book.depth(qx::Side(side), out, max);
}
// Copies up to max trades in sequence order, removes them, and returns the number copied.
QX_API int32_t qx_take_trades(Handle* h, qx::Trade* out, int32_t max) {
    const size_t k = std::min(h->trades.size(), size_t(std::max(max, 0)));
    if (k) std::memcpy(out, h->trades.data(), k * sizeof(qx::Trade));
    h->trades.erase(h->trades.begin(), h->trades.begin() + std::ptrdiff_t(k));
    return int32_t(k);
}
