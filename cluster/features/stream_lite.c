/*
 * stream_lite.c: STREAM-style memory bandwidth of one node (Copy, Scale,
 * Add, Triad), for PML-MPI's "memory bandwidth" hardware feature.
 *
 * This is our own short kernel written after the rules of McCalpin's STREAM
 * benchmark (each array much larger than the caches, first-touch
 * initialisation by the same OpenMP threads that later do the work, the best
 * of NTIMES runs, the first run discarded). It is NOT the official STREAM
 * source, so its numbers are reported as "STREAM-style".
 *
 * Usage:   OMP_NUM_THREADS=<physical cores> GOMP_CPU_AFFINITY="<cpu list>" ./stream_lite [n]
 *          n = elements per array (default 80,000,000 doubles = 640 MB per
 *          array, about 75x the 2 x 25 MB of L3 on this cluster's nodes)
 * Output (one line):
 *          threads=T n=N ntimes=K copy_mbs=.. scale_mbs=.. add_mbs=.. triad_mbs=.. check=ok|bad
 *          (MB/s = 10^6 bytes per second, as STREAM reports)
 * Build (on the master, system gcc 4.8.5):
 *          gcc -O2 -std=gnu99 -fopenmp -o stream_lite stream_lite.c
 */
#include <math.h>
#include <omp.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/time.h>

#define NTIMES 20

static double now(void)
{
    struct timeval t;
    gettimeofday(&t, NULL);
    return t.tv_sec + t.tv_usec * 1e-6;
}

int main(int argc, char **argv)
{
    long n = argc > 1 ? atol(argv[1]) : 80000000L;
    double *a = malloc(n * sizeof(double));
    double *b = malloc(n * sizeof(double));
    double *c = malloc(n * sizeof(double));
    const double s = 3.0;
    double best[4] = {1e30, 1e30, 1e30, 1e30};
    /* bytes moved per kernel: copy and scale read 1 array and write 1,
       add and triad read 2 and write 1 */
    const double bytes[4] = {2.0 * 8 * n, 2.0 * 8 * n, 3.0 * 8 * n, 3.0 * 8 * n};
    int threads = 1;

    if (!a || !b || !c) {
        printf("error=malloc_failed n=%ld\n", n);
        return 1;
    }

#pragma omp parallel
    {
#pragma omp master
        threads = omp_get_num_threads();
    }

    /* first touch: each thread initialises the pages it will use later */
#pragma omp parallel for schedule(static)
    for (long j = 0; j < n; j++) {
        a[j] = 1.0;
        b[j] = 2.0;
        c[j] = 0.0;
    }

    for (int k = 0; k < NTIMES; k++) {
        double t[4];

        t[0] = now();
#pragma omp parallel for schedule(static)
        for (long j = 0; j < n; j++)
            c[j] = a[j];
        t[0] = now() - t[0];

        t[1] = now();
#pragma omp parallel for schedule(static)
        for (long j = 0; j < n; j++)
            b[j] = s * c[j];
        t[1] = now() - t[1];

        t[2] = now();
#pragma omp parallel for schedule(static)
        for (long j = 0; j < n; j++)
            c[j] = a[j] + b[j];
        t[2] = now() - t[2];

        t[3] = now();
#pragma omp parallel for schedule(static)
        for (long j = 0; j < n; j++)
            a[j] = b[j] + s * c[j];
        t[3] = now() - t[3];

        if (k > 0) /* the first pass is a warm-up */
            for (int i = 0; i < 4; i++)
                if (t[i] < best[i])
                    best[i] = t[i];
    }

    /* Result check, as STREAM does: replay the four kernels on scalars. */
    double ea = 1.0, eb = 2.0, ec = 0.0;
    for (int k = 0; k < NTIMES; k++) {
        ec = ea;
        eb = s * ec;
        ec = ea + eb;
        ea = eb + s * ec;
    }
    int ok = 1;
    for (long j = 0; j < n; j += n / 1000 + 1)
        if (fabs(a[j] - ea) > 1e-8 * ea || fabs(b[j] - eb) > 1e-8 * eb || fabs(c[j] - ec) > 1e-8 * ec)
            ok = 0;

    printf("threads=%d n=%ld ntimes=%d copy_mbs=%.0f scale_mbs=%.0f add_mbs=%.0f triad_mbs=%.0f check=%s\n",
           threads, n, NTIMES, 1e-6 * bytes[0] / best[0], 1e-6 * bytes[1] / best[1],
           1e-6 * bytes[2] / best[2], 1e-6 * bytes[3] / best[3], ok ? "ok" : "bad");
    free(a);
    free(b);
    free(c);
    return ok ? 0 : 2;
}
