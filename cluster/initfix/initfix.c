/*
 * initfix.c: work around an Open MPI 2.1.1 openib start-up bug on this cluster.
 *
 * The bug (seen in Phase 2, job 32801): in about 1 of 25 MPI processes the
 * openib BTL fails to open mlx5_0 with
 *     ibv_exp_query_device: invalid comp_mask !!! (comp_mask = 0x14cfda0 valid_mask = 0x3)
 *     error obtaining device attributes for mlx5_0 errno says Invalid argument
 * With "--mca btl openib,vader,self" that process then cannot reach other
 * nodes and the whole launch aborts; at 64 ranks almost every launch would
 * fail. (With no BTL flags it would silently fall back to TCP instead.)
 *
 * Cause: Open MPI sets attr.comp_mask to every bit, which includes
 * IBV_EXP_DEVICE_ATTR_COMP_MASK_2, but never sets attr.comp_mask_2. The
 * struct lives in malloc()ed memory, so comp_mask_2 is whatever was left on
 * the heap, and the MLNX_OFED 4.5 inline check in verbs_exp.h rejects any
 * bit above 0x3 (IBV_EXP_DEVICE_ATTR_RESERVED_2 - 1).
 *
 * Fix: while MPI_Init runs, make glibc's malloc() return zero-filled memory
 * (mallopt(M_PERTURB, 255): new blocks are filled with 255 ^ 0xff = 0), so
 * comp_mask_2 starts at 0. Perturbation is switched off again before
 * MPI_Init returns, so nothing in the timed benchmark loop is affected.
 *
 * Used through the MPI profiling interface: this library defines MPI_Init
 * and MPI_Init_thread and calls the real PMPI_ versions. Loaded with
 *     mpirun ... -x LD_PRELOAD=<path>/libinitfix.so ...
 * Build (on the master):
 *     mpicc -O2 -fPIC -shared -o libinitfix.so initfix.c
 */
#include <malloc.h>
#include <mpi.h>

int MPI_Init(int *argc, char ***argv)
{
    int rc;
    mallopt(M_PERTURB, 255);
    rc = PMPI_Init(argc, argv);
    mallopt(M_PERTURB, 0);
    return rc;
}

int MPI_Init_thread(int *argc, char ***argv, int required, int *provided)
{
    int rc;
    mallopt(M_PERTURB, 255);
    rc = PMPI_Init_thread(argc, argv, required, provided);
    mallopt(M_PERTURB, 0);
    return rc;
}
