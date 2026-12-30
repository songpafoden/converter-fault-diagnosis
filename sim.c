/* Vienna rectifier power circuit, run by the unchanged PSIM controller.

   grid -> L -> node x -> upper diode (x->P), lower diode (N->x), bidirectional switch (x<->M)
   Voltages are measured from M, the middle of the two capacitors.

   One process runs one case, because the controller keeps its state in static variables.
   Usage: sim out.bin [name=value ...]   (the names are in the table in main) */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include "vienna_rectifier.c"
#include "tolerant.h"

enum { NONE, IA_ZERO, VAB_ZERO, VUP_GAIN, SA_OPEN, SA_SHORT, CUP_LOSS,
       IB_ZERO, VBC_ZERO, VDC_GAIN, SB_OPEN, SC_OPEN, SB_SHORT, SC_SHORT, CLOW_LOSS,
       IA_GAIN, IB_GAIN,
       /* never trained, to test the answer "I do not know this fault" */
       IA_STUCK, UP_LEAK, IA_OFFSET, IA_LOOSE, LA_SHORT, FUSE_C, TWO_FAULTS };

/* Normal random number (mean 0, deviation 1). Own generator, so a seed gives the same run everywhere. */
static unsigned long long rng = 1;
static double uniform(void)
{
    rng ^= rng << 13; rng ^= rng >> 7; rng ^= rng << 17;
    return ((rng >> 11) + 1) / 9007199254740994.0;
}
static double gauss(void) { return sqrt(-2.0 * log(uniform())) * cos(6.283185307 * uniform()); }

/* The six checks of 04-protection.md in power-electronics-study. Uses only what the DSP can see:
   the sensor values and the controller's own signals. Returns the fault code, 0 = no fault.
   The note does not say how the current error is measured. Here it is the length of the dq error. */
static int protect(const double *in, const double *out, int use4)
{
    static double wait4 = 0.0, wait5 = 0.0, wait6 = 0.0;
    const double US = 1e-6;
    double ic = -in[2] - in[3], up = in[5], low = in[4] - in[5];
    double grid = hypot(out[10], out[11]) / 311.13;
    wait4 = use4 && fabs(up - low) > 40.0     ? wait4 + US : 0.0;
    wait5 = hypot(out[21], out[22]) > 2.0     ? wait5 + US : 0.0;
    wait6 = (grid < 0.80 || grid > 1.15)      ? wait6 + US : 0.0;
    if (fabs(in[2]) > 15.0 || fabs(in[3]) > 15.0 || fabs(ic) > 15.0) return 1;
    if (in[4] > 780.0) return 2;
    if (up > 420.0 || low > 420.0) return 3;
    if (wait4 > 1e-3) return 4;
    if (wait5 > 3e-3) return 5;
    if (wait6 > 3e-3) return 6;
    return 0;
}

/* defaults = the circuit described in vienna_rectifier.c */
static double t_end = 0.8, v_line = 380.0, freq = 60.0, L = 0.005, C = 0.002, R = 245.0;
static double R_up = 0.0;               /* extra load on the upper capacitor, 0 = none */
static double fault = NONE, t_fault = 0.5, severity = 0.5;
static double t_rec = 0.0, rec_step = 1; /* record from t_rec, every rec_step microseconds */
static double substeps = 10;
static double R_new = 0.0, v_new = 1.0, t_event = -1.0; /* not faults: a new load (ohm) and a grid voltage factor. t_event -1 = at t_fault */
/* A real grid is not a clean sine: 5th and 7th harmonic (share of the voltage, angle) and unequal phases B and C */
static double h5 = 0.0, h7 = 0.0, p5 = 0.0, p7 = 0.0, k_eb = 1.0, k_ec = 1.0;
static double noise_i = 0.0, noise_v = 0.0, seed = 1; /* sensor noise, standard deviation in A and V */
/* How this one converter differs from the drawing. Factors for the parts, gain and offset for the sensors
   in the order vab, vbc, ia, ib, vdc, vup. */
static double k_L[3] = {1, 1, 1}, k_up = 1.0, k_low = 1.0;
static double gain[6] = {1, 1, 1, 1, 1, 1}, off[6] = {0};
static double protection = 0;           /* 1 = the fault checks may turn all switches off */
static double t_rule4 = 0;              /* rule 4 (imbalance) waits until this time, see check_startup.py */
static double tolerant = 0;             /* 1 = calculate the current when its sensor dies, see tolerant.h */
static struct { const char *name; double *p; } arg[] = {
    {"t_end",&t_end}, {"v_line",&v_line}, {"freq",&freq}, {"L",&L}, {"C",&C}, {"R",&R}, {"R_up",&R_up},
    {"fault",&fault}, {"t_fault",&t_fault}, {"severity",&severity},
    {"t_rec",&t_rec}, {"rec_step",&rec_step}, {"substeps",&substeps},
    {"R_new",&R_new}, {"v_new",&v_new}, {"t_event",&t_event},
    {"h5",&h5}, {"h7",&h7}, {"p5",&p5}, {"p7",&p7}, {"k_eb",&k_eb}, {"k_ec",&k_ec}, {"noise_i",&noise_i}, {"noise_v",&noise_v}, {"seed",&seed},
    {"protection",&protection}, {"tolerant",&tolerant}, {"t_rule4",&t_rule4},
    {"k_La",&k_L[0]}, {"k_Lb",&k_L[1]}, {"k_Lc",&k_L[2]}, {"k_up",&k_up}, {"k_low",&k_low},
    {"g0",&gain[0]}, {"g1",&gain[1]}, {"g2",&gain[2]}, {"g3",&gain[3]}, {"g4",&gain[4]}, {"g5",&gain[5]},
    {"o0",&off[0]}, {"o1",&off[1]}, {"o2",&off[2]}, {"o3",&off[3]}, {"o4",&off[4]}, {"o5",&off[5]} };
enum { N_ARG = sizeof arg / sizeof arg[0], N_SIG = 18 };

static void record(const float *r);

/* Run one case with the settings above. Returns 0, or 3 when the numbers blow up. */
static int simulate(void)
{
    /* The switch leaks through R_OFF when it is off. This lets node x float between the
       diodes when the current is zero, and costs about 0.3 % of the power. */
    const double R_OFF = 20000.0, CTRL = 1e-6, PI = 3.14159265358979;

    double i[3] = {0}, v_up = 0.0, v_low = 0.0, in[6], out[40] = {0};
    double C_up = C * k_up, C_low = C * k_low, dt = CTRL / (int)substeps, vp = v_line * sqrt(2.0 / 3.0);
    rng = 88172645463325252ULL ^ ((unsigned long long)seed * 2654435761ULL);
    for (int k = 0; k < 20; k++) uniform();
    long steps = lround(t_end / CTRL);
    double held = 0.0; int loose = 0, was = NONE;
    int code = 0, err = 0; char msg[256] = ""; void *user = NULL;

    for (long n = 0; n < steps; n++) {
        double t = n * CTRL, e[3], w = 2 * PI * freq * t;
        int bad = (t >= t_fault) ? (int)fault : NONE;
        int event = t >= (t_event < 0.0 ? t_fault : t_event);
        double amp = event ? vp * v_new : vp;
        if (event && R_new > 0.0) R = R_new;
        for (int k = 0; k < 3; k++) e[k] = amp * sin(w - k * 2 * PI / 3);
        if (h5 > 0.0 || h7 > 0.0)
            for (int k = 0; k < 3; k++) e[k] += amp * (h5 * sin(5 * (w - k * 2 * PI / 3) + p5) + h7 * sin(7 * (w - k * 2 * PI / 3) + p7));
        e[1] *= k_eb; e[2] *= k_ec;

        if (bad != was) {                    /* the moment of the fault */
            if (bad == LA_SHORT) k_L[0] *= severity;                       /* shorted turns in the inductor */
            if (bad == UP_LEAK)  R_up = severity;                          /* ohm across the upper capacitor */
            if (bad == FUSE_C) { i[0] = (i[0] - i[1]) / 2; i[1] = -i[0]; i[2] = 0.0; }
        }

        /* what the sensors tell the controller */
        in[0] = e[0] - e[1]; in[1] = e[1] - e[2];
        in[2] = i[0]; in[3] = i[1]; in[4] = v_up + v_low; in[5] = v_up;
        for (int k = 0; k < 6; k++) in[k] = gain[k] * in[k] + off[k];
        if (bad == IA_ZERO)  in[2] = 0.0;
        if (bad == VAB_ZERO) in[0] = 0.0;
        if (bad == VUP_GAIN) in[5] *= severity;
        if (bad == IB_ZERO)  in[3] = 0.0;
        if (bad != was) held = in[2];
        if (bad == IA_STUCK) in[2] = held;
        if (bad == IA_OFFSET) in[2] += severity;                           /* A */
        if (bad == IA_LOOSE) {                                             /* bad contact: may open or close every 0.5 ms */
            if (n % 500 == 0) loose = uniform() < 0.4;
            if (loose) in[2] = 0.0;
        }
        if (bad == TWO_FAULTS) in[2] = 0.0;
        was = bad;
        if (bad == IA_GAIN)  in[2] *= severity;
        if (bad == IB_GAIN)  in[3] *= severity;
        if (bad == VBC_ZERO) in[1] = 0.0;
        if (bad == VDC_GAIN) in[4] *= severity;
        if (noise_i > 0.0) { in[2] += noise_i * gauss(); in[3] += noise_i * gauss(); }
        if (noise_v > 0.0) { in[0] += noise_v * gauss(); in[1] += noise_v * gauss(); in[4] += noise_v * gauss(); in[5] += noise_v * gauss(); }
        const double seen = in[2];                                         /* tolerate() may replace it. The network must see the sensor itself */
        if (tolerant && !code) tolerate(t, CTRL, in, out);
        SimulationStep(t, CTRL, in, out, &err, msg, &user, 0, NULL);

        /* The checks start with the control: at 0.05 s, after the capacitors have charged */
        if (protection && !code && t >= 0.05) code = protect(in, out, t >= t_rule4);

        /* what the switches really do */
        int on[3] = { out[0] > 0.5, out[1] > 0.5, out[2] > 0.5 };
        if (code) on[0] = on[1] = on[2] = 0;
        if (bad == SA_OPEN)  on[0] = 0;
        if (bad == SA_SHORT) on[0] = 1;
        if (bad == SB_OPEN || bad == TWO_FAULTS) on[1] = 0;
        if (bad == SC_OPEN)  on[2] = 0;
        if (bad == SB_SHORT) on[1] = 1;
        if (bad == SC_SHORT) on[2] = 1;
        if (bad == CUP_LOSS) C_up = C * k_up * severity;
        if (bad == CLOW_LOSS) C_low = C * k_low * severity;

        if (t >= t_rec && n % (int)rec_step == 0) {
            float r[N_SIG] = { (float)t, (float)in[0], (float)in[1], (float)seen, (float)in[3], (float)in[4], (float)in[5],
                            (float)e[0], (float)i[0], (float)i[1], (float)i[2], (float)v_up, (float)v_low, (float)out[3], (float)code,
                            (float)tol_i[0], (float)tol_dead, (float)tol_i[1] };
            record(r);
        }

        for (int s = 0; s < (int)substeps; s++) {
            double x[3], i_p = 0.0, i_n = 0.0, v_m = 0.0, y = 0.0;
            for (int k = 0; k < 3; k++) {
                x[k] = on[k] ? 0.0 : i[k] * R_OFF;
                if (x[k] > v_up)        { x[k] = v_up;   i_p += i[k] - v_up / R_OFF; }
                else if (x[k] < -v_low) { x[k] = -v_low; i_n -= i[k] + v_low / R_OFF; }
            }
            const int phases = bad == FUSE_C ? 2 : 3;                      /* a blown fuse leaves two phases */
            for (int k = 0; k < phases; k++) { v_m += (e[k] - x[k]) / k_L[k]; y += 1.0 / k_L[k]; }
            v_m /= y;    /* M seen from the grid neutral: the currents add up to 0 */
            for (int k = 0; k < phases; k++) i[k] += (e[k] - x[k] - v_m) / (L * k_L[k]) * dt;
            double i_load = (v_up + v_low) / R, i_extra = R_up > 0.0 ? v_up / R_up : 0.0;
            v_up  += (i_p - i_load - i_extra) / C_up * dt;
            v_low += (i_n - i_load) / C_low * dt;
        }
        if (!isfinite(i[0]) || !isfinite(v_up)) return 3;
    }
    return 0;
}

#ifdef WEB
/* Browser version: JavaScript sets the parameters, calls run once, and reads the records.
   A new case needs a new instance of the module, for the same reason as one process per case. */
#define EXPORT(name) __attribute__((export_name(#name)))
static float records[N_SIG * 6000];
static int n_records = 0;
static void record(const float *r) { if (n_records < 6000) memcpy(records + N_SIG * n_records++, r, sizeof(float) * N_SIG); }
EXPORT(param_name) const char *param_name(int k) { return k < N_ARG ? arg[k].name : NULL; }
EXPORT(param_set) void param_set(int k, double v) { *arg[k].p = v; }
EXPORT(records_ptr) const float *records_ptr(void) { return records; }
EXPORT(run) int run(void) { int bad = simulate(); return bad ? -bad : n_records; }
#else
static FILE *f;
static void record(const float *r) { fwrite(r, sizeof(float), N_SIG, f); }

int main(int argc, char **argv)
{
    if (argc < 2) { fprintf(stderr, "usage: sim out.bin [name=value ...]\n"); return 2; }
    for (int a = 2; a < argc; a++) {
        char *eq = strchr(argv[a], '='), *end;
        int k = 0;
        if (eq) for (*eq = 0; k < N_ARG && strcmp(argv[a], arg[k].name); k++) {}
        if (!eq || k == N_ARG) { fprintf(stderr, "unknown argument: %s\n", argv[a]); return 2; }
        *arg[k].p = strtod(eq + 1, &end);
        if (end == eq + 1 || *end) { fprintf(stderr, "not a number: %s\n", eq + 1); return 2; }
    }
    if (substeps < 1 || rec_step < 1) { fprintf(stderr, "substeps and rec_step must be 1 or more\n"); return 2; }
    f = fopen(argv[1], "wb");
    if (!f) { perror(argv[1]); return 1; }

    int bad = simulate();
    if (bad) fprintf(stderr, "the simulation diverged\n");
    if (fclose(f)) { perror(argv[1]); return 1; }
    return bad;
}
#endif
