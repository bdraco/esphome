#pragma once

#include <cstddef>
#include <cstdint>

#include "esphome/core/defines.h"

// PROTOTYPE: buffers that are only ever read and written as aligned 32-bit words.
// On the ESP8266 the IRAM left after the code (up to 0x40108000 in the default 32 KB IRAM layout) allows only
// aligned 32-bit loads and stores: an 8 or 16-bit access raises LoadStoreError. ESPHOME_IRAM_WORD_DATA puts a
// buffer there; the native build links it into .text1 when it fits and into .bss otherwise.
// Every access must go through word_load()/word_store() so the compiler never narrows it or calls memcpy.

#ifdef USE_ESP8266_IRAM_WORD_DATA
#define ESPHOME_IRAM_WORD_DATA __attribute__((section(".iram.word_data"), aligned(4)))
#else
#define ESPHOME_IRAM_WORD_DATA __attribute__((aligned(4)))
#endif

namespace esphome {

/// Volatile so the compiler can never split, narrow or merge the access into a library call.
inline uint32_t word_load(const void *ptr) { return *static_cast<const volatile uint32_t *>(ptr); }
inline void word_store(void *ptr, uint32_t value) { *static_cast<volatile uint32_t *>(ptr) = value; }

/// True if ptr is in the 32-bit-only instruction RAM (for boot logs).
inline bool word_buffer_in_iram(const void *ptr) {
#ifdef USE_ESP8266
  auto addr = reinterpret_cast<uintptr_t>(ptr);
  return addr >= 0x40100000 && addr < 0x40110000;
#else
  return false;
#endif
}

}  // namespace esphome
