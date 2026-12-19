#pragma once

#include <cstddef>
#include <cstdint>
#include <cstdlib>

#include "esphome/core/defines.h"

#ifdef USE_ESP32
#include <esp_heap_caps.h>
#include <esp_memory_utils.h>
#endif

// PROTOTYPE: buffers that are only ever read and written as aligned 32-bit words.
// On the original ESP32 the IRAM left over after code is heap that allows only aligned 32-bit
// loads and stores (an 8 or 16-bit access raises LoadStoreError, and DMA cannot reach it).
// MALLOC_CAP_32BIT allocations try that IRAM first and fall back to DRAM.
// Every access to such a buffer must go through word_load()/word_store() (or plain uint32_t/pointer
// loads and stores) so the compiler never narrows it to l8ui/l16ui/s8i/s16i.

namespace esphome {

inline void *word_only_malloc(size_t bytes) {
  bytes = (bytes + 3) & ~size_t(3);
#ifdef USE_ESP32_VARIANT_ESP32
  return heap_caps_malloc(bytes, MALLOC_CAP_32BIT);
#elif defined(USE_ESP32)
  return heap_caps_malloc(bytes, MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
#else
  return malloc(bytes);  // NOLINT(cppcoreguidelines-no-malloc)
#endif
}

inline void word_only_free(void *ptr) {
#ifdef USE_ESP32
  heap_caps_free(ptr);
#else
  free(ptr);  // NOLINT(cppcoreguidelines-no-malloc)
#endif
}

/// Volatile so the compiler can never split or narrow the access.
inline uint32_t word_load(const void *ptr) { return *static_cast<const volatile uint32_t *>(ptr); }
inline void word_store(void *ptr, uint32_t value) { *static_cast<volatile uint32_t *>(ptr) = value; }

/// Allocate count objects of T (T must be 4 bytes) and zero them word by word (no memset).
template<typename T> T *word_only_alloc(size_t count) {
  static_assert(sizeof(T) == 4, "word-only buffers hold 32-bit elements");
  auto *buf = static_cast<uint32_t *>(word_only_malloc(count * 4));
  if (buf != nullptr) {
    for (size_t i = 0; i < count; i++)
      word_store(buf + i, 0);
  }
  return reinterpret_cast<T *>(buf);
}

/// Copy bytes from ordinary RAM into a word-only buffer one aligned word at a time;
/// the last word is zero padded.
inline void word_copy_in(void *dst, const uint8_t *src, size_t bytes) {
  auto *out = static_cast<uint32_t *>(dst);
  size_t i = 0;
  for (; i + 4 <= bytes; i += 4)
    word_store(out++,
               uint32_t(src[i]) | uint32_t(src[i + 1]) << 8 | uint32_t(src[i + 2]) << 16 | uint32_t(src[i + 3]) << 24);
  if (i < bytes) {
    uint32_t w = 0;
    for (unsigned shift = 0; i < bytes; i++, shift += 8)
      w |= uint32_t(src[i]) << shift;
    word_store(out, w);
  }
}

/// Byte index of a word-only buffer, read through a whole-word load (little endian).
inline uint8_t word_byte_at(const void *buf, size_t index) {
  return word_load(static_cast<const uint32_t *>(buf) + index / 4) >> ((index % 4) * 8);
}

/// True if ptr landed in the 32-bit-only IRAM heap (for boot logs).
inline bool word_buffer_in_iram(const void *ptr) {
#ifdef USE_ESP32
  return ptr != nullptr && esp_ptr_in_iram(ptr);
#else
  return false;
#endif
}

}  // namespace esphome
