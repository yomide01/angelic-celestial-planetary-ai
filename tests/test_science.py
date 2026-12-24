"""Science and engineering tools: 70 problems with known answers, wrong units, hostile input, references that don't exist (with a stand-in
for the internet), data, figures and reports. Nothing here opens a window or goes online.  Run: python -m pytest tests/test_science.py"""
from __future__ import annotations

import math
import os
import tempfile
from pathlib import Path

os.environ.setdefault("JUNIOR_DATA", tempfile.mkdtemp(prefix="junior-test-"))

import pytest  # noqa: E402

from jarvis.tools import science as S  # noqa: E402
from jarvis.tools import science_papers as P  # noqa: E402
from jarvis.tools.science_math import Q, Rec, work_through  # noqa: E402
from jarvis.tools.science_units import in_unit, parse_unit  # noqa: E402

# (field, question, unit of the answer, answer, where the answer comes from, the work for `calculate`)
PROBLEMS = [
    ("maths", "The integral of x^2*exp(x) from 0 to 1", "", math.e - 2, "by parts: e - 2", "integrate(x^2*exp(x), x, 0, 1)"),
    ("maths", "The real root of x^3 - 2x - 5 = 0", "", 2.0945514815, "Wallis's classic example", "solve(x^3 - 2*x - 5 = 0, x = 0 to 5)"),
    ("maths", "The determinant of the matrix [[2,-1,0],[-1,2,-1],[0,-1,2]]", "", 4, "second-difference matrix: n + 1", "det([[2,-1,0],[-1,2,-1],[0,-1,2]])"),
    ("maths", "The sum of k^3 for k = 1 to 20", "", 44100, "(n(n+1)/2)^2", "sum(k^3, k, 1, 20)"),
    ("maths", "The largest prime factor of 600851475143", "", 6857, "Project Euler, problem 3", "f = factors(600851475143)\n600851475143/(71*839*1471)"),
    ("maths", "The number of 5-card hands from a deck of 52", "", 2598960, "52!/(5! 47!)", "ncr(52, 5)"),
    ("maths", "17^23 modulo 100", "", 13, "repeated squaring by hand", "mod(17^23, 100)"),
    ("maths", "y' = -2y + 4 with y(0) = 0: the value y(1)", "", 2 * (1 - math.exp(-2)), "closed form 2(1 - e^(-2t))", "s = ode(y' = -2*y + 4, y(0) = 0, t = 0 to 1)\ns.y_end"),
    ("maths", "The smallest value of x + 16/x for x > 0", "", 8, "AM-GM: 2*sqrt(16)", "m = minimize(x + 16/x, x = 0.1 to 100)\nm.value"),
    ("maths", "The integral of sin(x)^2 from 0 to pi", "", math.pi / 2, "half the interval", "integrate(sin(x)^2, x, 0, pi)"),
    ("physics", "Time to fall 45 m from rest, g = 9.81 m/s^2, no drag", "s", math.sqrt(90 / 9.81), "t = sqrt(2h/g)", "h = 45 m\ng = 9.81 m/s^2\nsqrt(2*h/g)"),
    ("physics", "Energy of a photon of wavelength 500 nm", "eV", 2.479684, "hc = 1239.84198 eV nm", "h_planck*c0/(500 nm)"),
    ("physics", "Escape speed from the Earth: M = 5.972e24 kg, R = 6371 km", "km/s", 11.1860, "sqrt(2GM/R)", "sqrt(2*G_newton*5.972e24 kg/(6371 km))"),
    ("physics", "Wavelength where a 5778 K black body radiates most (per wavelength)", "nm", 501.518, "Wien: 2.897771955e-3 m K / T", "b_wien/(5778 K)"),
    ("physics", "De Broglie wavelength of an electron accelerated through 100 V (non-relativistic)", "nm", 0.1226426, "1.226426 nm / sqrt(V)", "h_planck/sqrt(2*m_e*q_e*100 V)"),
    ("physics", "Volume of 2 mol of ideal gas at 300 K and 150 kPa", "L", 33.25785, "nRT/p", "2 mol * R_gas * 300 K / (150 kPa)"),
    ("physics", "Heat to warm 2 kg of water from 20 to 100 degC with c = 4186 J/(kg K)", "kJ", 669.76, "m c dT", "2 kg * 4186 J/(kg*K) * 80 K"),
    ("physics", "g from a pendulum: L = 1.000 m, T = 2.007 s", "m/s^2", 9.80106, "4 pi^2 L / T^2", "4*pi^2*1.000 m/(2.007 s)^2"),
    ("physics", "The Lorentz factor at 0.9 of the speed of light", "", 2.2941573, "1/sqrt(1 - 0.81)", "1/sqrt(1 - 0.9^2)"),
    ("physics", "Voltage on a 100 uF capacitor charged from 12 V through 10 kohm, after 2 s", "V", 12 * (1 - math.exp(-2)), "V(1 - e^(-t/RC))", "12 V*(1 - exp(-2 s/(10 kohm*100 uF)))"),
    ("chemistry", "Molar mass of Ca3(PO4)2", "g/mol", 310.174, "3 x 40.078 + 2 x 30.973762 + 8 x 15.999", 'molar_mass("Ca3(PO4)2")'),
    ("chemistry", "pH of 0.10 mol/L acetic acid, Ka = 1.8e-5", "", 2.8753, "quadratic: x^2 + Ka x - Ka c = 0", "ph(0.10, Ka = 1.8e-5)"),
    ("chemistry", "Mass of CO2 from burning 1.00 kg of propane completely", "kg", 2.99401, "3 x 44.009 / 44.097", '1.00 kg/molar_mass("C3H8")*3*molar_mass("CO2")'),
    ("chemistry", "The coefficient of O2 when C8H18 + O2 -> CO2 + H2O is balanced with the smallest whole numbers", "", 25, "2 C8H18 + 25 O2 -> 16 CO2 + 18 H2O", 'balance("C8H18 + O2 -> CO2 + H2O")\nsolve(2*n = 2*16 + 18, n)'),
    ("chemistry", "Volume of 12 mol/L HCl needed to make 500 mL of 0.25 mol/L", "mL", 10.416667, "c1 V1 = c2 V2", "0.25 mol/L*500 mL/(12 mol/L)"),
    ("chemistry", "Equilibrium constant at 298.15 K for a standard Gibbs energy of -20 kJ/mol", "", 3190.7, "exp(8.06798)", "exp(20 kJ/mol/(R_gas*298.15 K))"),
    ("chemistry", "Percentage of carbon-14 (half-life 5730 years) left after 10000 years", "%", 29.8288, "2^(-1.745201)", "2^(-10000/5730) to %"),
    ("chemistry", "Voltage of a Zn/Cu cell, E0 = 1.10 V, reaction quotient 100, 2 electrons, 298.15 K", "V", 1.04084, "Nernst: 1.10 - 0.0128463 ln 100", "1.10 V - R_gas*298.15 K/(2*F_faraday)*ln(100)"),
    ("statistics", "Sample standard deviation of 2, 4, 4, 4, 5, 5, 7, 9", "", math.sqrt(32 / 7), "squares about the mean 5 add up to 32", "sd([2,4,4,4,5,5,7,9])"),
    ("statistics", "Probability that a standard normal value is below 1.96", "", 0.9750021, "normal table", "norm_cdf(1.96)"),
    ("statistics", "Probability of exactly 3 heads in 10 fair tosses", "", 120 / 1024, "C(10,3)/2^10", "binom_pmf(3, 10, 0.5)"),
    ("statistics", "Half-width of the 95% t confidence interval of a mean: n = 25, sd = 10", "", 4.12780, "t(0.975, 24) = 2.06390", "t_inv(0.975, 24)*10/sqrt(25)"),
    ("statistics", "Least-squares slope for x = 1,2,3,4,5 and y = 2.2,4.1,6.2,7.9,10.1", "", 1.96, "19.6/10 by hand", "fit = linfit([1,2,3,4,5], [2.2,4.1,6.2,7.9,10.1])\nfit.slope"),
    ("statistics", "People to survey for a proportion within 3 percentage points at 95% (worst case p = 0.5), rounded up", "", 1068, "1.96^2 x 0.25 / 0.03^2 = 1067.1", "ceil(norm_inv(0.975)^2*0.25/0.03^2)"),
    ("statistics", "Prevalence 1%, sensitivity 99%, specificity 95%: probability of being ill after a positive test, in percent", "%", 16.666667, "0.0099/0.0594", "0.01*0.99/(0.01*0.99 + 0.99*0.05) to %"),
    ("statistics", "Probability of 5 or more events when 3 are expected (Poisson)", "", 0.1847368, "1 - e^-3 (1 + 3 + 4.5 + 4.5 + 3.375)", "1 - sum(exp(-3)*3^k/fact(k), k, 0, 4)"),
    ("statistics", "Chi-square statistic for a fair die: 120 throws gave 18, 22, 20, 25, 15, 20", "", 2.9, "58/20 by hand", "sum(([18,22,20,25,15,20] - 20)^2)/20"),
    ("mechanical", "Tip deflection of a steel cantilever (E = 200 GPa), round 40 mm, 1 m long, 500 N at the tip", "mm", 6.63146, "F L^3/(3 E I)", "I = pi*(40 mm)^4/64\n500 N*(1 m)^3/(3*200 GPa*I)"),
    ("mechanical", "Largest bending stress in a simply supported 6 m beam, 150 mm wide, 300 mm high, 5 kN/m", "MPa", 10, "M = wL^2/8 = 22.5 kN m, S = 2.25e-3 m^3", "M = 5 kN/m*(6 m)^2/8\nM/(150 mm*(300 mm)^2/6)"),
    ("mechanical", "Euler buckling load of a pinned round steel rod, 20 mm, 1 m long, E = 200 GPa", "kN", 15.5031, "pi^2 E I / L^2", "I = pi*(20 mm)^4/64\npi^2*200 GPa*I/(1 m)^2"),
    ("mechanical", "Hoop stress in a thin cylinder: 2 MPa, 500 mm diameter, 10 mm wall", "MPa", 50, "pD/2t", "2 MPa*500 mm/(2*10 mm)"),
    ("mechanical", "Torque of a shaft that carries 15 kW at 1450 rpm", "N*m", 98.7864, "P/omega, 9549.3 P/n", "15 kW/(1450 rpm)"),
    ("mechanical", "Reynolds number: water 998 kg/m^3, 1.002 mPa s, 1.5 m/s, 50 mm pipe", "", 74700.6, "rho v D / mu", "998 kg/m^3*1.5 m/s*50 mm/(1.002 mPa*s)"),
    ("mechanical", "Friction pressure drop: f = 0.02 (Darcy), 100 m of 100 mm pipe, 2 m/s, 1000 kg/m^3", "kPa", 40, "f L/D rho v^2/2", "0.02*100 m/(100 mm)*1000 kg/m^3*(2 m/s)^2/2"),
    ("mechanical", "Log mean temperature difference, counterflow: hot 100 to 60 degC, cold 20 to 50 degC", "K", 44.8142, "10/ln(1.25)", "a = 50 K\nb = 40 K\n(a - b)/ln(a/b)"),
    ("mechanical", "Heat through a wall 0.2 m thick, k = 0.8 W/(m K), 10 m^2, 25 K difference", "W", 1000, "k A dT / d", "0.8 W/(m*K)*10 m^2*25 K/(0.2 m)"),
    ("mechanical", "Carnot efficiency between 800 K and 300 K, in percent", "%", 62.5, "1 - Tc/Th", "1 - 300 K/(800 K) to %"),
    ("mechanical", "Stress in a fully held steel bar warmed by 50 K: E = 200 GPa, alpha = 12e-6 per K", "MPa", 120, "E alpha dT", "200 GPa*12e-6 1/K*50 K"),
    ("mechanical", "Time to empty a 1 m wide round tank filled 2 m high through a 20 mm hole (ideal, g = 9.81 m/s^2)", "s", 1596.38, "(D/d)^2 sqrt(2h/g)", "(1 m/(20 mm))^2*sqrt(2*2 m/(9.81 m/s^2))"),
    ("mechanical", "Rate of a compression spring: wire 2 mm, mean coil 16 mm, 10 active coils, G = 79 GPa", "N/mm", 3.857422, "G d^4/(8 D^3 n)", "79 GPa*(2 mm)^4/(8*(16 mm)^3*10)"),
    ("electrical", "Divider: 12 V, 10 kohm above, 4.7 kohm below with a 10 kohm load across it: output", "V", 2.90723, "4.7k || 10k = 3197.28 ohm", "R = 4.7 kohm*10 kohm/(4.7 kohm + 10 kohm)\n12 V*R/(R + 10 kohm)"),
    ("electrical", "Corner frequency of an RC low-pass: 1.6 kohm and 100 nF", "Hz", 994.718, "1/(2 pi R C)", "1/(2*pi*1.6 kohm*100 nF)"),
    ("electrical", "Resonance frequency of 10 uH with 100 pF", "MHz", 5.0329212, "1/(2 pi sqrt(LC))", "1/(2*pi*sqrt(10 uH*100 pF)) to MHz"),
    ("electrical", "Junction temperature of a linear regulator, 12 V to 5 V at 0.5 A, 20 K/W to air at 40 degC", "degC", 110, "3.5 W x 20 K/W + 40", "40 degC + (12 V - 5 V)*0.5 A*20 K/W to degC"),
    ("electrical", "Voltage drop there and back: 15 A, 30 m one way, 2.5 mm^2 copper, 0.0175 ohm mm^2/m", "V", 6.3, "2 rho L I / A", "2*0.0175 ohm*mm^2/m*30 m*15 A/(2.5 mm^2)"),
    ("electrical", "Hours a 2000 mAh battery lasts at 80 mA for 1% of the time and 20 uA for the rest", "h", 2439.62, "average 0.8198 mA", "2000 mAh/(0.01*80 mA + 0.99*20 uA)"),
    ("electrical", "Impedance of 100 ohm in series with 50 mH at 50 Hz", "ohm", 101.2262, "sqrt(R^2 + (2 pi f L)^2)", "sqrt((100 ohm)^2 + (2*pi*50 Hz*50 mH)^2)"),
    ("electrical", "Real power of a balanced three-phase load: 400 V line to line, 20 A, power factor 0.85", "kW", 11.77794, "sqrt(3) V I cos phi", "sqrt(3)*400 V*20 A*0.85"),
    ("control", "Damping ratio of s^2 + 4s + 25", "", 0.4, "2 zeta wn = 4, wn = 5", "4/(2*sqrt(25))"),
    ("control", "Gain margin (as a factor) of 2/(s(s+1)(s+2)) in unity feedback", "", 3, "Routh: critical gain 6", "w = solve(w^2 = 2, w = 0.1 to 10)\nw*sqrt(w^2+1)*sqrt(w^2+4)/2"),
    ("civil", "Flow in a rectangular channel 2 m wide, 1 m deep, slope 0.001, Manning n = 0.013", "m^3/s", 3.06489, "A R^(2/3) sqrt(S)/n", "R = 2*1/(2 + 2*1)\n2*R^(2/3)*sqrt(0.001)/0.013*(1 m^3/s)"),
    ("civil", "Nominal moment of a concrete beam: b = 300 mm, d = 500 mm, As = 1500 mm^2, fc = 25 MPa, fy = 420 MPa", "kN*m", 283.871, "a = 98.8235 mm, As fy (d - a/2)", "a = 1500 mm^2*420 MPa/(0.85*25 MPa*300 mm)\n1500 mm^2*420 MPa*(500 mm - a/2)"),
    ("civil", "Largest ground pressure under a 2 m x 2 m footing with 600 kN and 60 kN m", "kPa", 195, "P/A (1 + 6e/L), e = 0.1 m", "600 kN/(2 m*2 m)*(1 + 6*0.1/2)"),
    ("civil", "Active earth force per metre on a 4 m wall: 18 kN/m^3, friction angle 30 deg (Rankine)", "kN/m", 48, "Ka = 1/3", "Ka = tan(45 deg - 15 deg)^2\n0.5*Ka*18 kN/m^3*(4 m)^2"),
    ("software", "Mean time in an M/M/1 system: 80 requests/s, 10 ms service", "ms", 50, "1/(mu - lambda)", "1/(1/(10 ms) - 80 1/s)"),
    ("software", "Time to send 10 GB (10^9 bytes each) at 100 Mbit/s", "s", 800, "8e10/1e8", "10 GB/(100 Mbps)"),
    ("software", "Hours down per year (8766 h) for 99.9%, 99.95% and 99.5% parts that are all needed", "h", 56.909, "1 - 0.993508", "(1 - 0.999*0.9995*0.995)*8766 h"),
    ("software", "Chance in percent that 1e9 random 64-bit ids collide, 1 - exp(-n^2/(2N))", "%", 2.67413, "n^2/2N = 0.0271051", "1 - exp(-(1e9)^2/(2*2^64)) to %"),
    ("software", "Storage in TB (10^12 bytes) for 2 million users writing 5 records of 1500 bytes a day for 365 days", "TB", 5.475, "2e6 x 5 x 1500 x 365", "2e6*5*1500 byte*365 to TB"),
    ("software", "Speed-up by Amdahl's law: 95% parallel on 16 cores", "", 9.142857, "1/(0.05 + 0.95/16)", "1/(0.05 + 0.95/16)"),
]


def number(value, unit: str) -> float:
    """The last result as a plain number in the unit that was asked for."""
    if isinstance(value, Rec) and value.value is not None:
        value = value.value
    if isinstance(value, list) and len(value) == 1:
        value = value[0]
    assert isinstance(value, Q), value
    if unit == "%":
        return float(value.v) * 100
    if not unit:
        assert not value.d, value
        return float(value.v)
    u = parse_unit(unit)
    assert value.d == u.d, (value, unit)
    return float(in_unit(Q(value.v, value.d, u, None, u.temp or ""))[0])


@pytest.mark.parametrize("p", PROBLEMS, ids=[f"{i}-{p[0]}" for i, p in enumerate(PROBLEMS, 1)])
def test_known_answers(p):
    done, error, _ = work_through(p[5])
    assert not error, error
    assert number(done[-1][1], p[2]) == pytest.approx(p[3], rel=2e-4)


CARDS = [                                      # the ready calculations against the same formulas by hand
    ("beam", "support = cantilever, L = 1 m, F = 500 N, d = 40 mm, E = 200 GPa", "6.6315 mm"), ("beam", "L = 6 m, w = 5 kN/m, b = 150 mm, h = 300 mm, E = 200 GPa", "= 10 MPa"),
    ("beam", "support = fixed, L = 6 m, w = 5 kN/m, I = 8360 cm^4, E = 210 GPa", "= 15 kN*m"),               # wL^2/12
    ("beam", "support = propped, L = 6 m, w = 5 kN/m, I = 8360 cm^4, E = 210 GPa", "at x = 3.47"),           # 0.5785 L from the fixed end
    ("column", "L = 1 m, d = 20 mm, E = 200 GPa, yield = 250 MPa", "15.503 kN"), ("shaft", "power = 15 kW, speed = 1450 rpm, d = 30 mm", "18.634 MPa"),
    ("stress", "sx = 80 MPa, sy = -40 MPa, txy = 25 MPa", "= 85 MPa"), ("pressure_vessel", "p = 2 MPa, D = 500 mm, t = 10 mm, yield = 250 MPa", "= 50 MPa"),
    ("spring", "d = 2 mm, D = 16 mm, n = 10", "3.8574 N/mm"), ("open_channel", "b = 2 m, y = 1 m, S = 0.001", "3.0648 m^3/s"), ("footing", "P = 600 kN, M = 60 kN*m, B = 2 m, L = 2 m", "195 kPa"),
    ("concrete_beam", "b = 300 mm, d = 500 mm, As = 1500 mm^2, fc = 25 MPa", "283.87 kN*m"), ("regulator", "Vin = 12 V, Vout = 5 V, I = 0.5 A, theta = 20 K/W, T_amb = 40 degC", "110 °C"),
    ("queue", "rate = 80 1/s, service = 10 ms", "50 ms"), ("control_loop", "num = [1], den = [1,3,2,0], Kp = 2", "gain margin 3 times"), ("availability", "parts = [99.9, 99.95, 99.5] %", "56.9 h"),
    ("heat_exchanger", "Th_in = 100 degC, Th_out = 60 degC, Tc_in = 20 degC, Tc_out = 50 degC, Q = 10 kW, U = 500 W/(m^2*K)", "44.814 K"),
    ("rc_filter", "R = 1.6 kohm, C = 100 nF", "994.72 Hz"), ("led_resistor", "Vs = 5 V, Vf = 2 V, If = 15 mA", "200 ohm"),
]


@pytest.mark.parametrize("what, given, has", CARDS)
def test_engineering(what, given, has):
    out = S.engineering(None, what, given)
    assert has in out, out


def test_engineering_warns():
    assert "qualified engineer" in S.engineering(None, "beam", "L = 4 m, F = 10 kN, b = 50 mm, h = 100 mm, material = S275")
    weak = S.engineering(None, "beam", "L = 4 m, F = 100 kN, b = 50 mm, h = 100 mm, material = S275")
    assert "FAILS" in weak and "above yield" in weak
    assert "TOO HOT" in S.engineering(None, "regulator", "Vin = 24 V, Vout = 5 V, I = 1 A")
    assert "Biot number above 0.1" in S.engineering(None, "cooling_time", "d = 0.2 m, material = PLA, h = 50 W/(m^2*K), T0 = 100 degC, T_inf = 20 degC, T_end = 40 degC")


@pytest.mark.parametrize("what, given, says", [
    ("beam", "L = 4, F = 10 kN", "No unit is guessed"), ("beam", "L = 4 kg, F = 1 N", "should be a length"), ("beam", "F = 10 kN", "still needed"), ("beam", "Z = 3", "isn't an input"),
    ("warp_drive", "x = 1", "there is no calculation"), ("shaft", "T = 5 N*m, d = 0 mm", "above zero"), ("heat_exchanger", "Th_in = 50 degC, Th_out = 40 degC, Tc_in = 20 degC, Tc_out = 60 degC, Q = 1 kW", "impossible"),
    ("fatigue", "smax = 100 MPa, smin = 0 MPa, material = aluminium 6061", "for steel")])
def test_engineering_refuses(what, given, says):
    out = S.engineering(None, what, given)
    assert out.startswith("Error") and says in out, out


@pytest.mark.parametrize("work, says", [
    ("5 m + 3 s", "can't add"), ("sqrt(4 m) + 1 m", "can't add"), ("exp(3 m)", ""), ("5 kg to m", "can't be turned into"), ("a = 5 J/kg*K", "two ways"), ("log(100)", "two things"), ("1/0", ""),
    ("solve(x^2 = 4 m, x = 0 kg to 5 kg)", ""), ("T = 20 degC\nT*2 V to J", ""), ("v = 30 m/s\nv^2/2 to Pa", "can't be turned into")])
def test_wrong_units_are_errors(work, says):
    out = S.calculate(None, work)
    assert out.startswith("Error") and says in out, out


def test_mixed_units():
    for work, has in (("5 ft 3 in to cm", "160.02 cm"), ("60 mph to km/h", "96.56"), ("1 psi to kPa", "6.89476 kPa"), ("30 degC to degF", "86 °F"), ("1 kWh to MJ", "3.6 MJ"), ("(100 lbf)*(2 ft) to J", "271.16"),
                      ("1 acre to m^2", "4046.8"), ("5 L/min to m^3/h", "0.3 m^3/h"), ("35 mpg to km/L", "14.8")):
        assert has in S.calculate(None, work), S.calculate(None, work)


def test_uncertainty():
    out = S.calculate(None, "L = 1.000 ± 0.002 m\nT = 2.007 ± 0.005 s\ng = 4*pi^2*L/T^2")
    assert "9.801 ± 0.053" in out
    assert "x - x = 0" in S.calculate(None, "x = 5.0 ± 0.1 m\nx - x")                       # the same measurement, not two


@pytest.mark.parametrize("work", [
    '__import__("os").system("calc")', "().__class__.__bases__", "open('x','w')", "eval('1')", "exec(1)", "x.__class__", "9^9^9^9", "9999999!", "((((" * 500, "sum(k, k, 1, 1e12)", "f(x) = f(x)\nf(1)",
    "a" * 13000, "solve(sin(1/x) = 0, x = -1 to 1)", "integrate(1/x, x, 0, 1)", "\x00\x01", "[" * 3000, "table(x, x = 0 to 1, 1e9)", "factors(2^400+1)", "print(open('/etc/passwd').read())", ""])
def test_hostile_input_is_harmless(work):
    import time
    t = time.time()
    out = S.calculate(None, work)
    assert isinstance(out, str) and len(out) < 12000 and time.time() - t < 40


def test_python_habits():
    assert "12.5664" in S.calculate(None, "import math\nr = 2\nprint(math.pi*r**2)")


# ── references: the internet is a stand-in here ──
REAL = [P._paper("Friction Factors for Pipe Flow", ["L. F. Moody"], 1944, "Transactions of the ASME", "10.1115/1.4018140"),
        P._paper("Deep learning", ["Yann LeCun", "Yoshua Bengio", "Geoffrey Hinton"], 2015, "Nature", "10.1038/nature14539"),
        P._paper("RETRACTED: A study that was withdrawn later on", ["A. Someone"], 1998, "Lancet", "10.1016/s0140")]


@pytest.fixture
def library(monkeypatch):
    monkeypatch.setattr(P, "by_doi", lambda d: next((p for p in REAL if p["doi"] == d.rstrip(".").lower()), None))
    for n in ("crossref", "openalex"):
        monkeypatch.setattr(P, n, lambda q, n=5, since=0: sorted(REAL, key=lambda p: -P.alike(P.claimed(q), p["title"])))
    monkeypatch.setattr(P, "arxiv", lambda *a, **k: [])


@pytest.mark.parametrize("ref, want", [
    ("Moody, L. F. (1944). Friction factors for pipe flow. Transactions of the ASME 66, 671-684.", "ok"),
    ("LeCun, Y., Bengio, Y., Hinton, G. (2015). Deep learning. Nature 521. doi:10.1038/nature14539", "ok"),
    ("10.1115/1.4018140", "ok"),
    ("LeCun, Y., Bengio, Y., Hinton, G. (2015). Deep learning. Nature 521. doi:10.1115/1.4018140", "wrong"),          # someone else's DOI
    ("Moody, L. F. (1987). Friction factors for pipe flow. Transactions of the ASME.", "wrong"),
    ("Colebrook, C. F. (1944). Friction factors for pipe flow. Transactions of the ASME.", "wrong"),
    ("Someone, A. (1998). A study that was withdrawn later on. Lancet.", "wrong"),
    ("Harrison, P. (2021). Quantum-enhanced fatigue prediction in recycled lattices. J. Adv. Mech. 44, 113. doi:10.1016/j.jasm.2021.104455", "missing"),
    ("Smith, J. (2019). Deep learning. Journal of Bridges 3, 1.", "missing"),
    ("Okoro, B. (2020). Friction factors for pipe flow in lunar habitats under reduced gravity. Acta Lunae 4.", "missing")])
def test_references(library, ref, want):
    assert P.check_one(ref)[0] == want, P.check_one(ref)


def test_no_internet_is_not_a_verdict(monkeypatch):
    def down(*a, **k):
        raise P.Offline("no answer")
    for n in ("by_doi", "crossref", "openalex", "arxiv"):
        monkeypatch.setattr(P, n, down)
    assert P.check_one("Moody, L. F. (1944). Friction factors for pipe flow. ASME.")[0] == "unknown"
    assert "NOT CHECKED" in P.check("1. 10.1115/1.4018140")


# ── data, figures, reports ──
def test_data(tmp_path):
    f = tmp_path / "messy.csv"
    f.write_text("Zeit;Wert;Wer\n0,0;1,0;A\n1,0;3,1;B\n2,0;4,9;A\n3,0;n/a;B\n4,0;9,1;A\n5,0;-999;B\n", encoding="cp1252")
    out = S.data_analysis(None, "describe", file=str(f))
    assert "1 missing" in out and "-999" in out and "text, 2 different" in out
    out = S.data_analysis(None, "fit", data="x: 1,2,3,4,5\ny: 2.2,4.1,6.2,7.9,10.1", figure=str(tmp_path / "f"))
    assert "a = 1.96" in out and (tmp_path / "f.png").stat().st_size > 5000
    assert "outside the data" in S.data_analysis(None, "fit", data="x: 1,2,3,4,5\ny: 2.2,4.1,6.2,7.9,10.1", at="50")
    out = S.data_analysis(None, "compare", data="before: 120,130,125,140,135\nafter: 115,128,119,133,130", paired=True)
    assert "t = 5.976" in out and "p = 0.00394" in out                                       # 5/(1.87083/sqrt(5))
    assert S.data_analysis(None, "fit", data="x: 1,2\ny: 1,2").startswith("Error")
    assert "never read" in S.data_analysis(None, "describe", file=str(Path(S.__file__).parents[2] / ".env"))


def test_plots_never_overwrite(tmp_path):
    for _ in range(2):
        assert "Saved" in S.plot(None, "line", "Decay", formulas="exp(-x/tau)", given="tau = 2", range="0 to 10", path=str(tmp_path / "a.png"))
    assert (tmp_path / "a (2).png").is_file()
    assert "protected" in S.plot(None, "line", "x", formulas="x", path=r"C:\Windows\System32\a.png")
    assert S.plot(None, "line", "x", formulas="k*x").startswith("Error")


def test_report(tmp_path):
    from jarvis.tools import documents as D
    S.plot(None, "line", "Decay", formulas="exp(-x)", path=str(tmp_path / "a.png"))
    text = ("## Theory\nHere $E = m c^2$ costs $5 and $10.\n\n$$\\sigma = \\frac{M c}{I}$$\n\n$$1/sqrt(f) = -2*log10(2.51/(Re*sqrt(f)))$$\n\n"
            f"![The decay]({tmp_path / 'a.png'})\n\nTable 1: Values.\n\n| a | b |\n|---|---|\n| $V_0$ | 2 |\n")
    for kind in ("docx", "pdf", "pptx"):
        assert "Created" in D.make_document(None, str(tmp_path / f"r.{kind}"), "Report", text)
    import docx
    xml = docx.Document(str(tmp_path / "r.docx")).element.xml
    assert xml.count("<m:oMath>") + xml.count("<m:oMath ") == 4 and "<m:f>" in xml and "pic:pic" in xml and "$5 and $10" in xml and "Figure 1: The decay" in xml
    assert "no picture file" in D.make_document(None, str(tmp_path / "s.pdf"), "x", "![a](missing.png)") and not (tmp_path / "s.pdf").exists()


@pytest.mark.parametrize("text", ["((", "}{", "\\frac", "x^", "", "\\left( a", "\\\\", "a/", "_", "\\sqrt[", "/" * 50, "{" * 200])
def test_broken_formulas(text):
    from jarvis.tools.science_equations import linear, omml, parse, placed
    tree = parse(text)
    linear(tree), omml(tree), placed(tree, 12)
