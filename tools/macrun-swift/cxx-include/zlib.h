/* zlib's interface, as far as the packages use it. */
#pragma once
#ifdef __cplusplus
extern "C" {
#endif
typedef unsigned char Bytef;
typedef unsigned long uLong;
typedef unsigned long uLongf;
typedef struct gzFile_s *gzFile;
#define Z_OK 0
#define Z_DEFAULT_COMPRESSION (-1)
#define Z_BEST_COMPRESSION 9
uLong compressBound(uLong);
gzFile gzopen(const char *, const char *);
int gzwrite(gzFile, const void *, unsigned);
int gzclose(gzFile);
int compress2(Bytef *, uLongf *, const Bytef *, uLong, int);
int compress(Bytef *, uLongf *, const Bytef *, uLong);
#ifdef __cplusplus
}
#endif
