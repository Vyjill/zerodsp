/* Smoke test of the C ABI: builds against zerodsp.h, links libzerodsp, checks frames quoted in docs/wire-format.md. */

#include <zerodsp.h>
#include <stdio.h>
#include <string.h>

static int failures;

#define CHECK(cond)                                                    \
    do {                                                               \
        if (!(cond)) {                                                 \
            fprintf(stderr, "%s:%d: failed: %s\n", __FILE__, __LINE__, #cond); \
            failures++;                                                \
        }                                                              \
    } while (0)

static const uint8_t GAIN_IN1_M11[] = {0x00, 0x0c, 0x44, 0x4a, 0xed, 0x25, 0x62, 0xd7, 0x7b,
                                       0x2a, 0x98, 0xa3, 0xfd, 0x00, 0xff, 0x1c, 0xa1};

/* Output 1, band 1: Bell, 440 Hz, Q 1.7, -3 dB, sequence bytes 01 to 04. */
static const uint8_t EQ_OUT1_B1[] = {
    0x00, 0x0b, 0x44, 0x4a, 0xed, 0x2a, 0x67, 0xd4, 0xfb, 0x2a, 0xe3, 0xfd, 0x00, 0xff, 0x01, 0xea,
    0x00, 0x0c, 0x44, 0x4a, 0xed, 0x25, 0x67, 0xd6, 0xfb, 0x2a, 0x62, 0xaf, 0xfd, 0x00, 0xff, 0x02, 0xcd,
    0x00, 0x0c, 0x44, 0x4a, 0xed, 0x25, 0x67, 0xd5, 0xfb, 0x2a, 0x63, 0x06, 0xfd, 0x00, 0xff, 0x03, 0x67,
    0x00, 0x0c, 0x44, 0x4a, 0xed, 0x25, 0x67, 0xd7, 0xfb, 0x2a, 0x9d, 0xc3, 0xfd, 0x00, 0xff, 0x04, 0x59,
};

int main(void) {
    uint8_t buf[4 * ZERODSP_FRAME_MAX];

    int32_t n = zerodsp_set(ZERODSP_PARAM_GAIN, ZERODSP_IN1, 0, -11.0, 0x1c, buf, sizeof buf);
    CHECK(n == (int32_t)sizeof GAIN_IN1_M11 && memcmp(buf, GAIN_IN1_M11, sizeof GAIN_IN1_M11) == 0);

    uint8_t seq = 0x01;
    n = zerodsp_set_eq(ZERODSP_OUT1, 1, ZERODSP_FILTER_BELL, 440, 1.7, -3, &seq, buf, sizeof buf);
    CHECK(n == (int32_t)sizeof EQ_OUT1_B1 && memcmp(buf, EQ_OUT1_B1, sizeof EQ_OUT1_B1) == 0);
    CHECK(seq == 0x05);

    CHECK(zerodsp_set(ZERODSP_PARAM_GAIN, ZERODSP_IN1, 0, -11.0, 0x1c, buf, 16) == ZERODSP_ERROR_BUFFER);
    CHECK(zerodsp_set(ZERODSP_PARAM_POLARITY, ZERODSP_IN1, 0, 1, 0x01, buf, sizeof buf) == ZERODSP_ERROR_ABSENT);
    CHECK(zerodsp_set(ZERODSP_PARAM_EQ_GAIN, ZERODSP_OUT1, 11, 0, 0x01, buf, sizeof buf) == ZERODSP_ERROR_BAND);
    CHECK(zerodsp_set_eq(ZERODSP_OUT1, 1, ZERODSP_FILTER_BELL, 440, 1.7, -3, NULL, buf, sizeof buf) == ZERODSP_ERROR_NULL);

    uint8_t param, channel, band, s;
    double value;
    n = zerodsp_decode(GAIN_IN1_M11, sizeof GAIN_IN1_M11, &param, &channel, &band, &value, &s);
    CHECK(n == (int32_t)sizeof GAIN_IN1_M11);
    CHECK(param == ZERODSP_PARAM_GAIN && channel == ZERODSP_IN1 && band == 0 && value == -11.0 && s == 0x1c);
    CHECK(zerodsp_decode(EQ_OUT1_B1, 16, NULL, NULL, &band, &value, NULL) == 16);
    CHECK(band == 1 && value == ZERODSP_FILTER_BELL);

    double min, max, step;
    CHECK(zerodsp_range(ZERODSP_PARAM_GAIN, &min, &max, &step) == 1 && min == -48.0 && max == 12.0 && step == 0.01);
    CHECK(zerodsp_range(ZERODSP_PARAM_EQ_Q, NULL, NULL, &step) == 0 && step == 0.1);
    CHECK(zerodsp_verified(ZERODSP_PARAM_EQ_FREQ, ZERODSP_OUT1, 10) == 1);
    CHECK(zerodsp_verified(ZERODSP_PARAM_EQ_FREQ, ZERODSP_IN1, 1) == 0);

    CHECK(zerodsp_poll(0x8b, buf, sizeof buf) == 9 && buf[7] == 0x8b && buf[8] == 0x29);
    CHECK(zerodsp_seq_next(0xfe) == 0x01 && zerodsp_seq_next(0x00) == 0x01);
    CHECK(strcmp(zerodsp_strerror(ZERODSP_ERROR_NULL), "NULL pointer") == 0);
    CHECK(strcmp(zerodsp_version(), "") != 0);

    if (failures) {
        fprintf(stderr, "%d check(s) failed\n", failures);
        return 1;
    }
    printf("C smoke test passed, libzerodsp %s\n", zerodsp_version());
    return 0;
}
