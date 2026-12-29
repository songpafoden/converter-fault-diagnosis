/* Keep running when the current sensor of phase A dies.

   The chip knows the voltages and its own switch commands, so it can calculate both currents all the time.
   Sensor dead:    only phase A disagrees with the calculation, and the sensor stays near 0.
   Switch broken:  the real currents change. Phase B disagrees too, half as much and with the opposite sign.
   After the alarm the calculated current of phase A goes to the controller instead of the sensor value.

   The voltage sensors are up to 1 % wrong, and the calculation adds this error up. While the current sensors work,
   the difference shows the voltage error, so three numbers per phase are learned: a constant and a share of each
   grid voltage. They stay fixed after the alarm.

   shortcut: runs every microsecond with the switch states, use the duty cycle once per PWM period on the DSP. */
#ifndef TOL_MIN
#define TOL_MIN 1.5      /* A. Healthy converters differ from the calculation by about 0.3 A */
#define TOL_ALIVE 0.4    /* A, average over about 0.1 ms */
#define TOL_WAIT 1e-4    /* s */
#ifndef TOL_LEARN
#define TOL_LEARN 170.0  /* V per A and second: learns in about 0.03 s */
#endif
#define TOL_SHARE 0.3    /* a broken switch gives about 0.5, a dead sensor about 0 */
#endif
static double tol_i[2] = {0}, tol_wait = 0.0, tol_other = 0.0, tol_sum[2] = {0}, tol_alive = 0.0, tol_w[2][3] = {{0}};
static int tol_dead = 0;                     /* 1 = the sensor of phase A is not used any more */

static void tolerate(double t, double dt, double *in, const double *gate)
{
    const double L_NOM = 0.005, TAU = 0.001, R_ZERO = 2000.0;
    const double e[3] = { (2 * in[0] + in[1]) / 3, (in[1] - in[0]) / 3, -(in[0] + 2 * in[1]) / 3 };
    const double up = in[5], low = in[4] - in[5];
    double i[3] = { tol_i[0], tol_i[1], -tol_i[0] - tol_i[1] }, x[3], v_m;
    for (int k = 0; k < 3; k++) {            /* switch on: middle point. Off: the diode follows the current */
        x[k] = gate[k] > 0.5 ? 0.0 : i[k] * R_ZERO;
        if (x[k] > up) x[k] = up;
        if (x[k] < -low) x[k] = -low;
    }
    v_m = -(x[0] + x[1] + x[2]) / 3;
    for (int k = 0; k < 2; k++) {
        const double see[3] = { 1.0, in[0] / 380.0, in[1] / 380.0 }, diff = in[2 + k] - tol_i[k];
        double v_error = 0.0;
        for (int m = 0; m < 3; m++) v_error += tol_w[k][m] * see[m];
        tol_i[k] += (e[k] - x[k] - v_m + v_error) / L_NOM * dt;
        if (k == 1 || !tol_dead) tol_i[k] += diff * dt / TAU;
        if (t > 0.15 && !tol_dead && tol_other <= 0.0 && fabs(diff) < TOL_MIN)
            for (int m = 0; m < 3; m++) tol_w[k][m] += TOL_LEARN * diff * see[m] * dt;
    }
    if (t < 0.05) return;                    /* the control has not started yet */
    if (tol_dead) {                          /* a dead sensor stays at 0. If it shows current again, it was not dead */
        tol_alive += (in[2] - tol_alive) * dt / 1e-4;
        if (fabs(tol_alive) < TOL_ALIVE) { in[2] = tol_i[0]; return; }
        tol_dead = 0; tol_other = 1e9;       /* go back to the sensor and do not blame it again */
    }

    /* Average both differences while phase A disagrees, then decide once. One noisy moment must not decide. */
    const double a = in[2] - tol_i[0], b = in[3] - tol_i[1];
    tol_other -= dt;
    if (tol_other > 0.0 && fabs(a) > TOL_MIN) tol_other = fmax(tol_other, 0.02);   /* still broken: keep the decision */
    if (fabs(a) < TOL_MIN || tol_other > 0.0) { tol_wait = tol_sum[0] = tol_sum[1] = 0.0; return; }
    tol_wait += dt; tol_sum[0] += a; tol_sum[1] += b;
    if (tol_wait < TOL_WAIT) return;
    if (-tol_sum[1] / tol_sum[0] < TOL_SHARE && fabs(in[2]) < 0.7) { tol_dead = 1; in[2] = tol_i[0]; }
    else tol_other = 0.02;                   /* something else is broken: do not blame the sensor for 20 ms */
}
