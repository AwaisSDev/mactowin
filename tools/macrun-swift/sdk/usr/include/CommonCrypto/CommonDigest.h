/* CommonCrypto's digests (maclayer's Swift SDK). */
#pragma once
#include <stdint.h>
#include <sys/types.h>
#ifdef __cplusplus
extern "C" {
#endif
typedef uint32_t CC_LONG;
typedef uint64_t CC_LONG64;
typedef struct CC_MD5state_st { uint32_t A, B, C, D, Nl, Nh, data[16]; int num; } CC_MD5_CTX;
typedef struct CC_SHA1state_st { uint32_t h0, h1, h2, h3, h4, Nl, Nh, data[16]; int num; } CC_SHA1_CTX;
typedef struct CC_SHA256state_st { uint32_t count[2], hash[8], wbuf[16]; } CC_SHA256_CTX;
typedef struct CC_SHA512state_st { uint64_t count[2], hash[8], wbuf[16]; } CC_SHA512_CTX;
#define CC_MD5_DIGEST_LENGTH 16
#define CC_MD5_BLOCK_BYTES 64
int CC_MD5_Init(CC_MD5_CTX * _Nonnull c);
int CC_MD5_Update(CC_MD5_CTX * _Nonnull c, const void * _Nullable data, CC_LONG len);
int CC_MD5_Final(unsigned char * _Nullable md, CC_MD5_CTX * _Nonnull c);
unsigned char * _Nullable CC_MD5(const void * _Nullable data, CC_LONG len, unsigned char * _Nullable md);
#define CC_SHA1_DIGEST_LENGTH 20
#define CC_SHA1_BLOCK_BYTES 64
int CC_SHA1_Init(CC_SHA1_CTX * _Nonnull c);
int CC_SHA1_Update(CC_SHA1_CTX * _Nonnull c, const void * _Nullable data, CC_LONG len);
int CC_SHA1_Final(unsigned char * _Nullable md, CC_SHA1_CTX * _Nonnull c);
unsigned char * _Nullable CC_SHA1(const void * _Nullable data, CC_LONG len, unsigned char * _Nullable md);
#define CC_SHA224_DIGEST_LENGTH 28
#define CC_SHA224_BLOCK_BYTES 64
int CC_SHA224_Init(CC_SHA256_CTX * _Nonnull c);
int CC_SHA224_Update(CC_SHA256_CTX * _Nonnull c, const void * _Nullable data, CC_LONG len);
int CC_SHA224_Final(unsigned char * _Nullable md, CC_SHA256_CTX * _Nonnull c);
unsigned char * _Nullable CC_SHA224(const void * _Nullable data, CC_LONG len, unsigned char * _Nullable md);
#define CC_SHA256_DIGEST_LENGTH 32
#define CC_SHA256_BLOCK_BYTES 64
int CC_SHA256_Init(CC_SHA256_CTX * _Nonnull c);
int CC_SHA256_Update(CC_SHA256_CTX * _Nonnull c, const void * _Nullable data, CC_LONG len);
int CC_SHA256_Final(unsigned char * _Nullable md, CC_SHA256_CTX * _Nonnull c);
unsigned char * _Nullable CC_SHA256(const void * _Nullable data, CC_LONG len, unsigned char * _Nullable md);
#define CC_SHA384_DIGEST_LENGTH 48
#define CC_SHA384_BLOCK_BYTES 128
int CC_SHA384_Init(CC_SHA512_CTX * _Nonnull c);
int CC_SHA384_Update(CC_SHA512_CTX * _Nonnull c, const void * _Nullable data, CC_LONG len);
int CC_SHA384_Final(unsigned char * _Nullable md, CC_SHA512_CTX * _Nonnull c);
unsigned char * _Nullable CC_SHA384(const void * _Nullable data, CC_LONG len, unsigned char * _Nullable md);
#define CC_SHA512_DIGEST_LENGTH 64
#define CC_SHA512_BLOCK_BYTES 128
int CC_SHA512_Init(CC_SHA512_CTX * _Nonnull c);
int CC_SHA512_Update(CC_SHA512_CTX * _Nonnull c, const void * _Nullable data, CC_LONG len);
int CC_SHA512_Final(unsigned char * _Nullable md, CC_SHA512_CTX * _Nonnull c);
unsigned char * _Nullable CC_SHA512(const void * _Nullable data, CC_LONG len, unsigned char * _Nullable md);
#ifdef __cplusplus
}
#endif
