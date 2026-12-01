# Tuning the NC position loop

This page is the method, not the numbers. Tuning values come from the machine; never present
one as "the right Kv". Any number below is a rule of thumb or a typical starting point and
says so.

**First question, always: who closes the position loop?** (`axis-parameters.md`, first
section). The NC position controller acts only when the drive takes a **velocity** set point
(CoE CSV, analog ±10 V, a terminal or an AX5000 in velocity mode). On a **CSP** drive the
drive closes the loop and nothing in the NC controller (Kv, Ka, pre-control weighting) has any
effect: skip to *CSP drives* at the end.

**Every move on this page is a step a person runs**, at reduced limits first, with the
machine's own safety in place and nobody in the axis's range of motion. Propose the steps and
the parameter changes (a parameter-change table: `config-changes.md`); don't run them.

## How the NC loop works (velocity-interface drive)

Each NC cycle the controller sends the drive a velocity command made of three parts:

- **velocity pre-control**: the set velocity, multiplied by the *pre-control weighting*
  (default 1.0, i.e. 100 %). Converted to a drive command through the **reference velocity**.
- **P term**: Kv × position lag. Kv is in (units/s) per unit of lag, i.e. 1/s.
- **acceleration pre-control** (controller types "with Ka"): Ka × set acceleration, Ka in
  seconds.

With the pre-control right, the P term only has to cover what the pre-control misses. That is
what makes the lag a diagnostic: its shape tells you which part is wrong.

| Lag looks like | Points to |
|---|---|
| a constant offset at **standstill** (analog drive) | a drive or analog offset; the P term holds it |
| at **constant velocity**, roughly proportional to the velocity, sign flips with direction | the reference velocity (wrong scaling between NC and drive), or pre-control weighting below 1 |
| at constant velocity, about the same size at every speed, sign flips with direction | friction; a step at each reversal can also be backlash |
| bumps shaped like the **set acceleration**: one sign while accelerating, the other while braking, near zero at constant velocity | acceleration pre-control missing or too small |
| the same, but leading (opposite sign) | Ka too large |
| ringing at constant velocity, overshoot at the target, hunting or noise at standstill | Kv too high |
| slow, creeping arrival at the target; lag slow to recover from a disturbance | Kv too low |

Without any pre-control the lag at constant velocity would be velocity ÷ Kv. Raising Kv to
shrink a lag that pre-control should have removed treats the symptom.

The controller types: *position controller P* (Kv only), *with two P constants (with Ka)*
(a Kv for standstill and one for moving, blended up to a velocity threshold V_dyn given as a
fraction of the reference velocity), and *PID (with Ka)* (adds Tn, Tv, Td, limits on the
I and D parts, and an option to switch the I part off while positioning). Most axes need
only Kv and Ka. Names vary slightly between builds.

## What to record

Recording setup (sample time, trigger, channels) belongs to **twincat-scope**: name the
channels and hand it over. Sample at the NC task cycle; a slower sample hides the ringing
you are looking for. Per axis:

| Channel | Why |
|---|---|
| set position, actual position | the move itself, overshoot at the target |
| position lag (`PosDiff`) | the main signal at every step |
| set velocity, actual velocity | ringing, how well the drive follows |
| set acceleration | to read the lag against it (Ka step) |
| torque or current, from the drive's process data if mapped | saturation, friction, a dragging brake |

`AXIS_REF.NcToPlc` carries the NC values (`SetPos`, `ActPos`, `PosDiff`, `SetVelo`,
`ActVelo`, `SetAcc`); Scope can also read them from the NC directly. Keep one recording
before and one after each change.

## Procedure (velocity-interface drive)

Change one parameter at a time, and record before and after.

**0. Before any tuning.**

- Triage is done (`triage.md`): the axis enables, has no pending error, and moves.
- Scaling and direction are checked with a short, slow move that was measured
  (`axis-parameters.md` → *Scaling*). A wrong factor shows up as a lag that grows with speed
  and looks like a tuning problem.
- The reference velocity is calculated from the drive's scaling and the mechanics
  (`axis-parameters.md` → *Reference velocity*), not guessed.
- The **drive's own velocity and current loops** are tuned in the drive tool (Drive Manager 2
  for an AX5000, TE5960 autotuning, or the vendor's tool). The NC position loop sits on top
  of the velocity loop and cannot make up for a poor one. That tuning is outside this skill.
- Reduced limits: a low maximum velocity and acceleration for the tests. **Position-lag
  monitoring stays on** (rule 8). A lag error during tuning is a finding: stop and look at the
  recording; don't widen the window to get past it.
- Note the current values (`axis_xti.py show`), so every change can be undone.

**1. Standstill offset (analog drives).** Enable, don't move, record the lag for a few
seconds. A steady non-zero lag means the drive turns slowly at a zero command and the P term
holds it there: the offset velocity is about Kv × that lag. Correct it in the drive's offset
adjustment first. The NC controller also has an automatic offset calibration; it is slow by
design (a filter time in seconds), and a filter time set too short can make the axis
oscillate slowly.

**2. Kv.** Pre-control weighting at 1.0, Ka at 0. Run moves in both directions with a
constant-velocity stretch, at a moderate speed. Then raise Kv in small steps, about ×1.2 to
×1.5 each (Beckhoff's rule of thumb), and after each step look at:

- the constant-velocity stretch: actual velocity steady, the lag flat apart from noise;
- the arrival at the target: no overshoot, no springing back, no hunting;
- standstill: quiet, no buzzing or noise.

At the first sign of oscillation, go back about 20 % from that value (again Beckhoff's rule
of thumb) for a stability margin. If the axis oscillates at about the same frequency whatever
the Kv, suspect the drive's velocity loop or a mechanical resonance, not the NC: that is the
drive tool's work.

**3. Check the reference velocity.** With Kv fixed, run constant-velocity moves at two or
three speeds in both directions, and read the mean lag on each constant stretch. If the lag
is near zero at every speed, the reference velocity is right. If it grows with speed, the
NC's idea of the drive's full-scale speed is off. With set velocity *v*, mean lag *e* (set
minus actual, so positive means the axis lags) and the current reference velocity *V_ref*:

    corrected V_ref ≈ V_ref × v / (v + Kv × e)

A large correction means the drive's speed scaling or the mechanics differ from what was
assumed: find out which, rather than only typing in the new number. After a change,
re-check Kv (step 2), because the loop gain changed with it.

**4. Acceleration pre-control Ka.** Needs a controller type with Ka. With Kv and the
reference velocity set, run a move with a clear acceleration and braking phase and read, at
the peak of each, the lag *e* and the set acceleration *a*:

    Ka ≈ Kv × e / a      (seconds; work it out for acceleration and for braking, take the mean)

Set it and record again: the lag bumps should shrink towards the noise. If the lag now
reverses during acceleration, Ka is too large. Ka is roughly the delay of the drive's
velocity response; Beckhoff puts it below about ten NC cycles, which is a useful sanity
check, not a target.

**5. Leave the rest alone unless there is a reason.**

- **Pre-control weighting** stays at 1.0. Beckhoff names reducing it for special cases such as
  a hydraulic valve with a sharp characteristic, or an axis that overshoots. Before you lower
  it to cure overshoot, rule out Kv too high and a wrong reference velocity: a weighting
  below 1 brings back a lag proportional to velocity. Sample axis files carry
  `Controller/CtrPara@PriorControlFactor="1"`, which by its name is this weighting; not
  checked against XAE.
- **Two P constants**: a different Kv at standstill and in motion, for example a stiffer hold
  at rest. Tune the moving value as in step 2 first.
- **I part, dead band**: for an axis that does not settle (static friction, backlash, weak
  holding torque). A dead band trades accuracy for quiet: the controller ignores lag inside
  it. Say how much accuracy that gives up.

**6. Finish.**

- Raise the limits to the real dynamics in steps, recording the worst move (fastest, hardest
  acceleration) each time.
- Size the position-lag window and filter time from that recording, with a margin you can
  justify, and say what margin you used (`axis-parameters.md` → *Position lag*).
- Size the target window and in-target time from the process tolerance and the recorded
  settling.
- Hand over the final values as a parameter-change table, with the before and after
  recordings.

## CSP drives: the NC controller is not the lever

On a CSP axis (target position 0x607A mapped; also the AX8000, an AX5000 or an EL72x1 in
position mode) the drive closes the position loop. NC Kv, Ka and the pre-control weighting
do nothing. The levers are:

- **The drive's own loops**: its position gain, velocity loop, current loop, filters, and any
  feed-forward the drive computes itself. Tuned in the drive tool (Drive Manager 2, TE5960
  autotuning, the vendor's tool). Outside this skill: say so and hand off.
- **Velocity feed-forward through the velocity offset, 0x60B1.** In CSP the drive adds this
  value to its velocity loop's input. Where the drive can map it, linking the NC's set
  velocity to it reduces the drive's following error at speed. In public sample projects the
  NC drive output `nDataOut2` carries the NC's velocity (linked to target velocity 0x60FF on a
  velocity-mode axis); using it for 0x60B1 is the usual route, but not verified on hardware
  here. Check three things: the drive maps 0x60B1 (**ethercat-esi**); the units match (0x60B1
  is in the drive's velocity units, not NC units: **cia402-motion**); and the drive does not
  already compute its own velocity feed-forward from the position steps, or the two add up.
  The torque offset, 0x60B2, is the same idea one level down; how the drive uses it is
  drive territory.
- **The NC's view of the lag**: dead-time compensation or the drive's own following error,
  0x60F4 (`axis-parameters.md`, first section). That makes the NC's lag honest; it does not
  tune anything.

To judge a CSP axis, record set and actual position, the NC lag, the drive's following error
(0x60F4) if mapped, set and actual velocity, and torque or current, and hand the recording to
**twincat-scope**. Lag monitoring rules are the same as above.

## Status

Restated in our own words from Beckhoff's NC controller documentation and standard
position-control practice. Not run on a real drive, and not part of the simulated field
tests: a simulated axis has no velocity loop to tune. The parameter names are as InfoSys
gives them and may read slightly differently in a given XAE build.

Sources: Beckhoff InfoSys, TwinCAT NC general documentation (`tcncgeneral`), pages
3447772427 and 3447799819; TF50x0 NC PTP documentation, page 3443964683; read 2026-11-30.
