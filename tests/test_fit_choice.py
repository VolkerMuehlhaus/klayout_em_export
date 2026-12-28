# Batch test (KLayout -z -nc -rx -r, or plain Python): which snp2le fit Create Circuit takes (tools/spice_wrapper.py
# equivalent_circuit), with a stand-in for snp2le, and the check whether a circuit grows on its own
# (tools/fit_stability.py; that part needs numpy).
import os
import sys
import tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
sys.path.insert(0, os.path.join(HERE, "..", "python"))
import spice_wrapper

failed = []
folder = tempfile.mkdtemp()


def check(ok, text):
    print(("ok    " if ok else "FAIL  ") + text)
    if not ok:
        failed.append(text)


def choose(fits, order=None, skipped=None, max_states=None):
    """(order taken, orders run, notes) for fits {order: (rms, growth rate)}; an order not in it fails. skipped: {order:
    states} of the fits that are too large for snp2le's passive refit."""
    run = []

    def fit_at(snp, out, fmt, thermal_noise, n, limit=None):
        run.append(n)
        limits.add(limit)
        if n not in fits:
            return False, [], type("Result", (), {"stdout": "", "stderr": "no fit"}), []
        with open(out, "w") as f:
            f.write(f"* order {n}\n.SUBCKT amp_le p1 p2\n.ENDS\n")
        report = [f"[ OK ] x -> {out}  (ngspice, rms={fits[n][0]:.2e}  order={n})"]
        if n in (skipped or {}):
            report.append(f"       note: convex passive refit skipped: {skipped[n]} states (ports x model order), above "
                          "the limit of 100")
        return True, report, None, []

    def rate(fit, circuit):
        fit.rate = fits[fit.order][1]
        fit.grows = fit.rate > 1e5

    limits.clear()
    spice_wrapper._fit_at, spice_wrapper.Fit.check = fit_at, rate
    out = os.path.join(folder, "amp_le.cir")
    name, pins, notes = spice_wrapper.equivalent_circuit("x.s2p", out, "ngspice", True, object(), order,
                                                          max_states)
    check((name, pins) == ("amp_le", 2), "the subcircuit's name and pins")
    return int(open(out).readline().split()[-1]), sorted(run), notes


limits = set()          # the limits of the passive refit that the fits were run with
original = spice_wrapper.Fit.check
try:
    import fit_stability
except ImportError as e:
    fit_stability = None
    print(f"not checked, no numpy: {e}")
if fit_stability is not None:
    taken, run, notes = choose({6: (1e-3, -1), 10: (1e-4, -1), 16: (1e-5, -1)})
    check((taken, run, notes) == (10, [6, 10], []), f"the lowest close and stable order: {taken}, {run}, {notes}")
    taken, run, notes = choose({6: (1e-4, 1e12), 10: (1e-4, -1)})
    check((taken, run, notes) == (10, [6, 10], []), f"a close fit that grows is not taken: {taken}, {run}, {notes}")
    taken, run, notes = choose({6: (1e-2, 1e10), 10: (8e-4, 1e12), 16: (1e-4, 1e13), 8: (1e-3, -1), 12: (6e-4, 1e12),
                                20: (5e-5, 1e12)})
    check(taken == 8 and run == [6, 8, 10, 12, 16, 20] and "not as close" in notes[0] and len(notes) == 1,
          f"no close one is stable: a usable stable one, with a note: {taken}, {notes}")
    taken, run, notes = choose({6: (1e-2, 1e10), 10: (2e-3, 7e8), 16: (1e-4, 1e13), 8: (3e-3, 2e8), 12: (9e-4, 1e13),
                                20: (5e-5, 1e12)})
    check(taken == 16 and len(notes) == 1 and "UNSTABLE" in notes[0] and "choose fit order 8" in notes[0],
          f"none is stable: the usual one, with a warning that names the slowest: {taken}, {notes}")
    taken, run, notes = choose({6: (1e-2, 1e12), 10: (2e-3, 1e12), 16: (1e-4, 1e13), 8: (3e-3, 1e12), 12: (9e-4, 1e13),
                                20: (5e-5, 1e12)})
    check(taken == 16 and "No fit order tried is better" in notes[0], f"none is any use: {notes}")
    taken, run, notes = choose({8: (3e-3, 2e8)}, order=8)
    check((taken, run) == (8, [8]) and "UNSTABLE" in notes[-1], f"the order asked for: {taken}, {run}, {notes}")
    taken, run, notes = choose({6: (1e-3, -1), 10: (8e-4, -1)})
    check((taken, run) == (10, [6, 10, 16]), f"a higher order failed: the last one that worked: {taken}, {run}")
    check(limits == {None}, "snp2le's own limit for the passive refit")
    # stable fits that are not close enough to be taken: the advice names the closest of them and calls it stable
    # (it said "grows slowest, by a factor of 10 in less than 1 ps": the time of a rate below 0)
    amplifier = {6: (1e-2, -3e3), 10: (2.7e-3, -1e3), 16: (1.8e-4, 1e13), 8: (3.1e-3, 1.8e8), 12: (8.6e-4, 1e13),
                 20: (4.5e-5, 1e13)}
    taken, run, notes = choose(amplifier)
    check(taken == 16 and "choose fit order 10: the circuit is stable with it" in notes[0]
          and "slowest" not in notes[0] and "passive" not in notes[0].split("choose")[1], f"a stable order: {notes}")
    # fits too large for snp2le's passive refit: the limit for the closest one that is not too expensive
    amplifier[10] = (1.7e-3, 7e8)
    sizes = {8: 104, 10: 117, 12: 156, 16: 195, 20: 260}
    taken, run, notes = choose(amplifier, skipped=sizes)
    check(taken == 16 and "choose fit order 6: the circuit is stable" in notes[0] and "for fit order 10" in notes[0]
          and "to 117 or more" in notes[0], f"the passive fit limit to try: {notes}")
    taken, run, notes = choose({16: (1.8e-4, 1e13)}, order=16, skipped=sizes)
    check(taken == 16 and "UNSTABLE" in notes[0] and "passive fit limit" not in notes[0], f"195 states: no advice: {notes}")
    taken, run, notes = choose({10: (1.7e-3, 7e8)}, order=10, skipped=sizes)
    check("for fit order 10" in notes[-1] and "to 117 or more" in notes[-1], f"a fixed order: {notes}")
    taken, run, notes = choose({10: (2.7e-3, -1e3)}, order=10, max_states=140)
    check(taken == 10 and limits == {140} and not any("UNSTABLE" in n for n in notes), f"a limit of 140: {limits}, {notes}")

    # a one-port with the constant reflection factor D is a resistor of 50 (1 + D) / (1 - D) ohm: with D = 1.5 it is
    # -250 ohm, and 1 pF across it grows with 1 / (250 ohm x 1 pF) = 4e9 1/s; with D = 0.5 (150 ohm) it decays
    spice_wrapper.Fit.check = original
    SPICE = ("* a fit\n.SUBCKT one p1\nV1 p1 s1 0.0\nR1 s1 0 50.0 noisy=0\nGd1_1 0 s1 p1 0 {g}\nFd1_1 0 s1 V1 {d}\n"
             ".ENDS one\n")
    VACASK = ("// a fit\nsubckt one (p1)\n  V1 (p1 s1) vsource dc=0.0\n  R1 (s1 GND) resistor r=50.0 noisy=0\n"
              "  Gd1_1 (GND s1 p1 GND) vccs gain={g}\n  Fd1_1 (GND s1) cccs ctlinst=\"V1\" gain={d}\nends\n")
    circuit = spice_wrapper.Circuit("test")
    circuit.em_nodes = ["n1"]
    circuit.items = [("C", "C1", "n1", "0", "1p")]
    for name, text in (("ngspice", SPICE), ("VACASK", VACASK)):
        rates = []
        for d in (1.5, 0.5):
            path = os.path.join(folder, f"one_{name}_{d}.cir")
            with open(path, "w") as f:
                f.write(text.format(g=d / 50, d=d))
            rates.append(fit_stability.growth(path, circuit))
        check(abs(rates[0] / 4e9 - 1) < 1e-3 and rates[1] < 0, f"{name}: growth rates {rates[0]:.4g}, {rates[1]:.4g} 1/s")
    fit = spice_wrapper.Fit(6, path, [], [])
    with open(path, "a") as f:
        f.write("Z9 a b something\n")
    check("UnknownElement" in (fit.check(circuit) or "") and not fit.grows, "an unknown element: not checked, and said so")
    check([fit_stability.value_of(t) for t in ("1m", "2.4k", "1e-3", "10meg", "999.847")] ==
          [1e-3, 2400.0, 1e-3, 1e7, 999.847], "SPICE numbers")
    check(fit_stability.time_text(4.6e8) == "5 ns", fit_stability.time_text(4.6e8))
print("FAILED: " + "; ".join(failed) if failed else "all passed")
