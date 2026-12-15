#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <ctype.h>
#include <errno.h>
extern int getopt(int, char * const[], const char *);
extern char *optarg; extern int optind;

struct person { char name[16]; int age; };
static int by_age(const void *a, const void *b) { return ((const struct person *)a)->age - ((const struct person *)b)->age; }
static long fib(int n) { return n < 2 ? n : fib(n - 1) + fib(n - 2); }

int main(int argc, char **argv) {
    int verbose = 0, c; const char *out = "suite-out.txt";
    while ((c = getopt(argc, argv, "vo:")) != -1) {
        if (c == 'v') verbose = 1; else if (c == 'o') out = optarg; else return 2;
    }
    printf("opts: verbose=%d out=%s rest=%d\n", verbose, out, argc - optind);
    printf("fib(20) = %ld\n", fib(20));
    printf("math: sqrt(2)=%.6f pow(2,10)=%g pi~%.3f sin(1)=%.4f\n", sqrt(2.0), pow(2, 10), 3.14159265, sin(1.0));
    char *buf = malloc(64); strcpy(buf, "Hello"); strcat(buf, ", Windows");
    for (char *p = buf; *p; p++) *p = toupper((unsigned char)*p);
    printf("string: %s (len %zu)\n", buf, strlen(buf)); free(buf);
    struct person people[] = {{"carol", 41}, {"alice", 29}, {"bob", 35}, {"dave", 23}};
    qsort(people, 4, sizeof people[0], by_age);
    printf("sorted:"); for (int i = 0; i < 4; i++) printf(" %s(%d)", people[i].name, people[i].age); printf("\n");
    FILE *f = fopen(out, "w"); if (!f) { perror("fopen"); return 1; }
    for (int i = 1; i <= 3; i++) fprintf(f, "line %d: %05.1f%%\n", i, i * 33.3);
    fclose(f);
    f = fopen(out, "r"); char line[64]; int n = 0;
    while (fgets(line, sizeof line, f)) { n++; if (verbose) printf("  read: %s", line); }
    fclose(f); printf("file: %d lines read back\n", n);
    if (!fopen("/definitely/missing/file", "r")) printf("errno for missing file: %d (%s)\n", errno, strerror(errno));
    char num[32]; snprintf(num, sizeof num, "%x|%-5d|%+d|%c|%s", 255, 42, 7, 'Z', "ok");
    printf("snprintf: [%s] strtol=%ld\n", num, strtol("-0x1f", NULL, 16));
    return 0;
}
