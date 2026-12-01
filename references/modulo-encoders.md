# Modulo axes, encoders, dual feedback and backlash

Classic NC with `Tc2_MC2`. Parameter names are as the NC PTP documentation and XAE 4024 show
them; `.xti` paths are given where a public sample file shows them. Nothing on this page has
been run, not even on a simulated axis: it is built from the `Tc2_MC2` and NC PTP
documentation. Report at that precision.

## Modulo axes

**The NC has no separate rotary axis type.** Every NC axis has one continuous absolute
position. The **modulo factor** only adds a second view of it: `Axis.NcToPlc.ModuloActPos` /
`ModuloActTurns` and `ModuloSetPos` / `ModuloSetTurns`. A conveyor running for ever and a
rotary table use the same mechanism, and `MC_MoveAbsolute` still works on the absolute
position of a modulo axis.

**Where it is set.** Both settings are **encoder** parameters (axis > *Enc* > *Parameter*):

| XAE | `.xti` | Run time (`MC_AxisParameter`) |
|---|---|---|
| *Modulo Factor (e.g. 360.0°)*: the travel of one modulo period, in axis units | `Encoder/EncPara@ModuloFactor` | `AxisEncoderModuloValue` |
| *Tolerance Window for Modulo Start* | `Encoder/EncPara@ToleranceWndModuloStart` | `AxisModuloToleranceWindow` |

Keep the encoder scaling exact (numerator and denominator, `axis-parameters.md` → *Scaling*,
example 2): a rounded factor makes the modulo position creep by a little every turn.

Because the absolute position keeps counting, **software limits act on the absolute
position**: on an axis that turns endlessly they stop it after a few turns. Switch them off
on such an axis, or make them wide enough, and say why.

### `MC_MoveModulo`

Positions to a target **within the modulo period**. `Position` must not be negative;
`Direction` is an `MC_Direction`.

`MC_Direction` in `Tc2_MC2`: `MC_Positive_Direction` (1), `MC_Shortest_Way` (2),
`MC_Negative_Direction` (3), `MC_Current_Direction` (4), `MC_Undefined_Direction` (128).
Other motion libraries declare a type with the same name; with several loaded, write
`Tc2_MC2.MC_Direction`. The `MC_MoveModulo` documentation describes only positive, negative
and shortest way; `MC_Current_Direction` is in the enum, but its behaviour with
`MC_MoveModulo` is not described there. Don't rely on it without testing on your build.

From standstill, with a modulo factor of 360:

- **Positive or negative**: the axis goes to the target in that direction, less than one
  turn for a target in [0, 360). A target equal to the current modulo position **does not
  move**. Each modulo factor added to the target adds one turn: from 90, positive to 450 is
  exactly one turn, to 0 travels 270 and to 360 travels 630.
- **Shortest way**: the shorter route, never more than half a period. Extra turns are not
  allowed; a target of a full period or more is refused with an error.
- **On a moving axis** the block cannot reverse it: the target is reached in the current
  direction, and the NC chooses the number of turns. Check `Error`: if a stop at the target
  is no longer possible (a stop already running, a software limit in the way), the axis
  stops somewhere else.

**The tolerance window.** The window extends the modulo tolerance value on both sides of the
target. If the **set** position is already inside it, the axis takes the short way to the
target, **even against the commanded direction**: with a window of 1 and a target of 90,
positive direction from 90.9 moves back 0.9, not forward 359.1. Outside the window the
commanded direction holds: from 91.1, positive direction to 90 travels 358.9.

Why it matters: `MC_Reset` and `MC_Power` set the set position to the actual position, which
after standstill is a hair off the last target. Without a window, the next positive move to
"the same" position 90 from 90.001 becomes almost a full turn. So:

- size the window larger than the position scatter after a stop or a re-enable, and smaller
  than any backwards move the process can tolerate;
- compute targets from `ModuloSetPos` / `ModuloSetTurns`, never from the actual position,
  which fluctuates with the lag;
- for counted full turns (an indexing table, one turn per cycle), the documentation also
  suggests computing an absolute target from the set position and using `MC_MoveAbsolute`.

### Modulo axis or a linear axis that wraps?

Some code keeps a linear axis and pulls its position back every turn with `MC_SetPosition`.
Prefer the modulo factor: the absolute position stays continuous, couplings, cams and touch
probes see no jump, and `MC_MoveModulo` does the arithmetic. A wrap by `MC_SetPosition` is a
position jump every time: do it only at standstill, and remember that it leaves
`ST_AxisStatus.Homed` as it was (`homing.md`) and moves the software limits' meaning with
it. With an absolute encoder and endless travel, use the *ABSOLUTE (modulo)* reference
system below instead of either.

## Encoders: what the NC makes of the feedback

The **encoder type** chosen in XAE says what hardware delivers the position (a terminal, a
CoE or SoE drive's feedback, an SSI interface, a simulation encoder). The simulated one is
what `axis_xti.py lint` reports as S1. Its other encoder parameters decide what the number
means:

- **Scaling** (numerator / denominator) and **Position Bias**, the zero offset added to the
  encoder position (`Encoder/EncPara@Offset`; `MC_AxisParameter.AxisEncoderOffset`). On an
  absolute axis this offset is the commissioning offset of `homing.md` → *6*.
- **Encoder Mask**: increments until the raw value overflows. **Encoder Sub Mask**:
  increments per motor revolution, which for a single-turn encoder is its absolute range.
- **Reference System**: how the NC treats the value at start-up. The physical encoder does
  not decide this; an absolute encoder set to *INCREMENTAL* still needs homing.

| Reference System | At start-up | Use for |
|---|---|---|
| *INCREMENTAL* | position unknown: home it | any encoder, used incrementally |
| *INCREMENTAL (singleturn absolute)* | with NC retain data and *Data Persistence*, restores the last position; a single-turn absolute encoder may have moved up to half a turn | single-turn absolute feedback on a multi-turn travel |
| *ABSOLUTE* | position from the encoder; an overflow within the travel is a runtime error | multi-turn absolute, mounted so the travel never crosses its overflow |
| *ABSOLUTE MULTITURN RANGE (with single overflow)* | position from the encoder, at most one overflow in the travel; needs both end positions (software limits) parameterised; travel shorter than the *Encoder Mask* range | multi-turn absolute that cannot be mounted overflow-free |
| *ABSOLUTE SINGLETURN RANGE (with single overflow)* | the same, with the *Encoder Sub Mask* range: travel under one encoder turn | single-turn absolute on a short travel |
| *ABSOLUTE (modulo)* | needs NC retain data, *Data Persistence* and the modulo factor; the position comes up inside the modulo range; while off the axis may move by at most half the absolute range | endless axes with absolute feedback (conveyor, rotary table) |

Every mode that restores a position from retain data depends on retain storage working on
the target. What our field test saw on a Windows VM, and what that does not prove, is in
`homing.md` → *NC retain data*.

## Two encoders on one axis

An NC axis can carry more than one encoder, each under its own name (`Enc` and, for
example, `Enc_2`). Each has its own scaling, offset, soft limits and homing
parameters, and `axis_xti.py` keys each one by name (`Encoder[Enc_2]/EncPara@...`): lint
checks scaling and soft limits on every encoder, and diff pairs encoders by name.

**Which one closes the loop depends on who closes the position loop** (rule 6,
`axis-parameters.md`):

- **Velocity interface** (the NC closes the position loop): the NC controls on the active
  encoder. A load encoder as the active one closes the loop around the mechanics (full closed
  loop); the drive's velocity loop still runs on its motor feedback. Backlash and elasticity
  are then inside the position loop, which usually means a lower Kv than on the motor
  encoder.
- **Position interface** (CSP: the drive closes the loop): the drive regulates on the
  feedback it is configured for. A load encoder read by the NC closes no loop; the NC lag
  then includes the mechanical error, so size lag monitoring for that, and keep the scaling
  of both in the same axis units. For a real full closed loop on such a drive, the drive must
  use the load encoder itself (a drive feature, for example the AX5000's second feedback; its
  objects are **cia402-motion** and **ethercat-esi** territory).

**Switching.** `MC_SelectControlLoop` (`Tc2_MC2`, TwinCAT 3.1.4024 or later) activates
another control loop created under the axis, by number (`EncoderIndex`, 0–9). In a Beckhoff
application note on AX5000 loop switching, each loop pairs its own encoder with its own
controller (*Ctrl*, *Ctrl2*), so scaling, soft limits and lag monitoring are set per loop. The documentation does not say in
which axis states the switch is allowed or what the position does at the switch; plan it at
standstill, compare both encoders' positions before switching, and test it on the machine at
reduced limits. The encoder directions must agree (`axis-parameters.md` → *Direction*), or
the axis runs away after the switch.

`MC_SetEncoderScalingFactor` changes the active encoder's scaling at run time (an option
selects another encoder by index). `ENCODERSCALINGMODE_ABSOLUTE` recomputes the position from
zero with the new factor, a jump, so only at standstill; `ENCODERSCALINGMODE_RELATIVE` keeps
the current position by shifting an internal offset. It is a run-time change, not a
configuration change: `runtime-parameters.md`.

## Backlash

Where the encoder sits decides what backlash does:

- **encoder on the motor** (the usual case): on reversal the encoder sees motion before the
  load moves, so the load falls short by the play. Positive compensation value.
- **an extra encoder with play between it and the drive**: negative compensation value. This
  arrangement tends to make the axis hard to control (oscillation at standstill).
- **load encoder closing the loop**: the loop sees the load itself and corrects the play; no
  compensation needed, but the play is now inside the loop (*Two encoders* above).

**How to compensate in the NC.** The *Backlash* parameter on the axis's *Other Settings*
(`MC_AxisParameter.AxisBacklash`) is kept for compatibility only; the documentation says not
to use it in new projects. The current way is the `MC_BacklashCompensation` block, which works
through **Position Correction**:

- enable *Position Correction* (axis or encoder *Parameter* page;
  `AxisEnablePosCorrection`), or the block cannot act. That is a configuration change
  (`config-changes.md`).
- inputs: `Enable`, `Backlash` (signed; left at its default, the block reads the NC's own
  backlash value), `CompensationInPositiveDirection` (default FALSE: compensate when moving
  negative), `Ramp` (a velocity limit for the compensating motion), `DisableMode` (keep the
  last correction or drop it to zero); output `Limiting`.
- Position Correction is one channel. If something else uses it too, add both corrections in
  the PLC and feed the sum through `MC_PositionCorrectionLimiter`.
- the correction does not move the software limits.
- **switch backlash compensation and position correction off while homing**; the last
  direction of travel decides which side of the play becomes the reference.

**When to fix the mechanics instead.** Compensation corrects a play that is constant and
repeatable. Measure it with reversals at several positions along the travel and at working
load. If it varies along the travel, with load or with wear, by more than the process
tolerance, or if the axis hunts at standstill, compensation hides the problem: fix the play
(preload, gearbox, coupling) or close the loop on a load encoder. Values come from the
machine; never present a number as the right backlash value.
