
#define _GNU_SOURCE
#include <stdio.h>
#include <stdint.h>
#include <time.h>
#include <unistd.h>
static inline uint64_t rdtsc(void) {
    unsigned lo, hi;
    __asm__ __volatile__("rdtsc" : "=a"(lo), "=d"(hi));
    return ((uint64_t)hi << 32) | lo;
}
static double now_s(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + ts.tv_nsec / 1e9;
}
int main(void) {
    for (int i = 0; i < 5; i++) {
        double t0 = now_s();
        uint64_t c0 = rdtsc();
        usleep(200000);
        uint64_t c1 = rdtsc();
        double t1 = now_s();
        printf("%.9f %.0f\n", t1 - t0, (double)(c1 - c0));
    }
    return 0;
}
