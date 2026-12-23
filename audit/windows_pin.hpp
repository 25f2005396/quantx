#pragma once
#ifdef _WIN32
extern "C" __declspec(dllimport) void* __stdcall GetCurrentThread(); extern "C" __declspec(dllimport) unsigned long long __stdcall SetThreadAffinityMask(void*, unsigned long long);
inline int pin() { return SetThreadAffinityMask(GetCurrentThread(), 1ull << 4) != 0; }
#else
inline int pin() { return 0; }
#endif
