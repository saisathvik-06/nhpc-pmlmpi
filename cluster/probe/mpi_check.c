/*
 * mpi_check.c: Phase 1 sanity check for multi-node MPI.
 *
 * 1. Every rank prints its rank and hostname (shows placement).
 * 2. Rank 0 and rank P/2 (on the second node when launched with
 *    --map-by ppr:<k>:node on 2 nodes) do a ping-pong:
 *      8 B x 1000 round trips  -> one-way latency (us)
 *      1 MiB x 100 round trips -> one-way bandwidth (MB/s)
 *    This is only a rough check that the chosen transport works and
 *    behaves differently; OSU benchmarks give the real numbers later.
 * 3. One MPI_Allgather and one MPI_Alltoall with a correctness check.
 *
 * Build: mpicc -O2 -o mpi_check mpi_check.c
 */
#include <mpi.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static double pingpong(int me, int peer, char *buf, int bytes, int iters)
{
    MPI_Barrier(MPI_COMM_WORLD);
    double t0 = MPI_Wtime();
    for (int i = 0; i < iters; i++) {
        if (me == 0) {
            MPI_Send(buf, bytes, MPI_CHAR, peer, 0, MPI_COMM_WORLD);
            MPI_Recv(buf, bytes, MPI_CHAR, peer, 0, MPI_COMM_WORLD, MPI_STATUS_IGNORE);
        } else if (me == peer) {
            MPI_Recv(buf, bytes, MPI_CHAR, 0, 0, MPI_COMM_WORLD, MPI_STATUS_IGNORE);
            MPI_Send(buf, bytes, MPI_CHAR, 0, 0, MPI_COMM_WORLD);
        }
    }
    return (MPI_Wtime() - t0) / (2.0 * iters); /* one-way time, seconds */
}

int main(int argc, char **argv)
{
    MPI_Init(&argc, &argv);
    int me, np, len;
    char host[MPI_MAX_PROCESSOR_NAME];
    MPI_Comm_rank(MPI_COMM_WORLD, &me);
    MPI_Comm_size(MPI_COMM_WORLD, &np);
    MPI_Get_processor_name(host, &len);

    /* placement, printed in rank order */
    for (int r = 0; r < np; r++) {
        if (r == me) { printf("rank %d of %d on %s\n", me, np, host); fflush(stdout); }
        MPI_Barrier(MPI_COMM_WORLD);
    }

    int peer = np / 2;
    const int big = 1 << 20;
    char *buf = malloc(big);
    memset(buf, 1, big);

    pingpong(me, peer, buf, 8, 100);                 /* warm-up */
    double lat = pingpong(me, peer, buf, 8, 1000);
    pingpong(me, peer, buf, big, 10);                /* warm-up */
    double bwt = pingpong(me, peer, buf, big, 100);

    if (me == 0)
        printf("pingpong 0<->%d: 8B one-way %.2f us, 1MiB one-way %.1f MB/s\n",
               peer, lat * 1e6, big / bwt / 1e6);

    /* collectives with a correctness check */
    int *s = malloc(np * sizeof(int)), *r = malloc(np * sizeof(int));
    int ok = 1;
    for (int i = 0; i < np; i++) s[i] = me * 1000 + i;
    MPI_Allgather(&s[0], 1, MPI_INT, r, 1, MPI_INT, MPI_COMM_WORLD);
    for (int i = 0; i < np; i++) if (r[i] != i * 1000) ok = 0;
    MPI_Alltoall(s, 1, MPI_INT, r, 1, MPI_INT, MPI_COMM_WORLD);
    for (int i = 0; i < np; i++) if (r[i] != i * 1000 + me) ok = 0;
    int all_ok;
    MPI_Reduce(&ok, &all_ok, 1, MPI_INT, MPI_LAND, 0, MPI_COMM_WORLD);
    if (me == 0) printf("allgather+alltoall correctness: %s\n", all_ok ? "OK" : "FAILED");

    free(buf); free(s); free(r);
    MPI_Finalize();
    return 0;
}
