#!/usr/bin/env python3
"""Model of the Diamond wild hook's search, for checking its shiny rate (needs numpy).

Grass, lead without an encounter ability: each candidate is the game's Method J
(slot roll, nature roll, PID loop until the nature matches). The candidate
positions are the hook's own (diamond_wild.py). The harness agrees with this
model encounter by encounter, so the model can measure the rate over far more
encounters than the harness can run.

    python tools/model_wild_search.py ODDS ENCOUNTERS [SEED]
"""
import sys, numpy as np
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1] / "src"))
from kirapatch_ds.diamond_wild import attempts_for_odds, search_window, search_span, lcg_jump
odds, n_enc = int(sys.argv[1]), int(sys.argv[2])
tsv = 12345 ^ 54321
M, A = np.uint32(0x41C64E6D), np.uint32(0x6073)
attempts = attempts_for_odds(odds); window, stride = search_window(attempts); span = search_span(window)
bits = span.bit_length() - 1
offs = (np.arange(1, attempts, dtype=np.uint64) * stride) % window
def adv(state, steps):
    m, a = lcg_jump(int(steps)); return (state * m + a) & 0xFFFFFFFF
jumps = [lcg_jump(int(o)) for o in offs]
jm = np.array([j[0] for j in jumps], dtype=np.uint32); ja = np.array([j[1] for j in jumps], dtype=np.uint32)
def methodj_shiny(s):
    s = s * M + A; s = s * M + A
    nature = (s >> 16) // 0xA3E
    pid = np.zeros_like(s); active = np.ones(s.shape, bool)
    while active.any():
        idx = np.nonzero(active)[0]
        a = s[idx] * M + A; b = a * M + A
        p = (a >> 16) | ((b >> 16) << 16); s[idx] = b
        d = (p % 25) == nature[idx]; pid[idx[d]] = p[d]; active[idx[d]] = False
    return ((pid >> 16) ^ (pid & 0xFFFF) ^ tsv) < 8
rng = np.random.default_rng(int(sys.argv[3]) if len(sys.argv) > 3 else 1)
hits = 0
for _ in range(n_enc):
    s0 = int(rng.integers(0, 1 << 32))
    h = ((s0 * 0x9E3779B1) & 0xFFFFFFFF) >> (32 - bits)
    base = np.uint32(adv(s0, h))
    cands = np.concatenate([[np.uint32(s0)], base * jm + ja]).astype(np.uint32)
    hits += bool(methodj_shiny(cands).any())
target = 1 - (1 - 1/8192) ** attempts
print(f"1/{odds}: {hits}/{n_enc} = 1 in {n_enc/max(hits,1):.2f}; target 1 in {1/target:.2f}; expected {target*n_enc:.0f} +/- {2*(n_enc*target*(1-target))**.5:.0f}")
