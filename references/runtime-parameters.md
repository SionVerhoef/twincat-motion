# Reading and writing axis parameters at run time

`Tc2_MC2` can read and change NC axis parameters from the PLC. This page is about **PLC code
that does that**, written for review. The agent itself never writes a parameter to a running
NC, over ADS or any other way (rule 2), and a run-time write is never the way to change the
configuration (rule 3, `config-changes.md`).

Built from the `Tc2_MC2` and NC PTP documentation. Only the reads were run, on a simulated
axis (sim, 4024.55); no write on this page has been run anywhere.

## The blocks

| Block | Does |
|---|---|
| `MC_ReadParameter` / `MC_ReadBoolParameter` | read one LREAL / BOOL parameter. Level-triggered `Enable`; `ReadMode` `E_ReadMode.READMODE_ONCE` or `READMODE_CYCLIC`; `Value` with `Valid` |
| `MC_ReadParameterSet` | read the whole parameter set into an `ST_AxisParameterSet` (rising edge on `Execute`). It cannot be written back as a set |
| `MC_WriteParameter` / `MC_WriteBoolParameter` | write one value to the running NC (rising edge on `Execute`) |
| `MC_WriteParameterPersistent` / `MC_WriteBoolParameterPersistent` | the same, and also store it in the NC's start-up list (below) |

The parameter is chosen with `ParameterNumber : MC_AxisParameter`. "Parameter" means the NC
axis's own parameters, not the drive's: drive objects are read and written with CoE or SoE
blocks, which is **cia402-motion** and **ethercat-esi** territory.

With `READMODE_CYCLIC`, `Valid` toggled TRUE and FALSE every cycle (sim, 4024.55). Read
`Value` and `Error`; don't gate on `Valid`.

## `MC_AxisParameter`: names that point at the same parameter

The enum has PLCopen names and Beckhoff names (`Axis...`). Several of them address the
**same** NC parameter, and the PLCopen names do not mean what they suggest:

- `MaxVelocitySystem`, `MaxVelocityAppl`, `AxisVeloMax` and `AxisMaxVelocity` are all the
  axis's one maximum velocity. There is no separate "application" limit.
- `MaxAccelerationSystem` and `MaxAccelerationAppl` address the **default** acceleration,
  the same as `AxisAcc`; likewise the deceleration names and `AxisDec`, and the jerk names and
  `AxisJerk`. The NC's maximum acceleration and deceleration are separate entries
  (`AxisMaximumAcceleration`, `AxisMaximumDeceleration`).
- `SWLimitPos` / `SWLimitNeg` are `AxisMaxSoftPosLimit` / `AxisMinSoftPosLimit`, and
  `EnableLimitPos` / `EnableLimitNeg` their enables.

So writing `MaxAccelerationAppl` changes the acceleration every move with `Acceleration` 0
uses. Prefer the `Axis...` names in new code; they say what they change.

`AxisTargetPosition`, `AxisRemainingTimeToGo`, `AxisRemainingDistanceToGo` and
`AxisMcSetPositionOffset` are status values, read only. `AxisGearRatio` applies only to a
coupled slave, and only very small changes are allowed while it moves.

## How long a write lasts

| Written with | Running NC | After a TwinCAT restart | After activating a configuration |
|---|---|---|---|
| `MC_WriteParameter` | changed | lost | lost |
| `MC_WriteParameterPersistent` | see below | restored at start-up | **lost**: activation clears the stored list |
| XAE online *Download* + *OK* / *Save now* | changed | lost / kept | lost |
| a configuration change (`config-changes.md`) | after activation | kept | it *is* the configuration |

The persistent blocks store the value in an initialisation list in the NC. At every start
the NC loads the configured values and then overwrites them from that list, before the task
runs. Activating a new configuration empties the list. The documentation does not say
whether the persistent write also changes the running value at once; read it back with
`MC_ReadParameter` before relying on it.

**What this means for the files.** A persistent or online-downloaded value is on the machine
but in none of the project's files. `axis_xti.py` reads the project, so its `show`, `lint` and
`diff` don't see it, and the next activation from the project silently undoes it. When a
machine behaves unlike its `.xti`, ask whether the application or a person wrote parameters
at run time, and read the live value (`MC_ReadParameter`, or XAE online). A value meant to
last belongs in the configuration.

## Which parameters to change at run time

The documentation does not list which parameters may be written in which axis state; it says
only that the parameters which can be changed at run time are written one at a time. This is
our guidance, not a Beckhoff list. Check `Error` on every write and look the `ErrorID` up
with `nc_error.py`.

- **Meant for it**: default acceleration, deceleration and jerk (`AxisAcc`, `AxisDec`,
  `AxisJerk`), manual and homing velocities, jog increments. Usually better still: pass the
  dynamics as inputs of the move block, which changes nothing global.
- **With care, at standstill**: software limit positions (an axis already outside new limits
  will refuse to move, or stop), the target and position-range windows (`axis-parameters.md`
  → *Target window*), the slave gear ratio (above).
- **They move the position frame: treat like homing.** Encoder scaling, numerator,
  denominator and offset, the modulo factor, the encoder mask and reference system. Only at
  standstill, only disabled if possible, and re-establish the homed state afterwards. For a
  scaling change on a moving axis use `MC_SetEncoderScalingFactor` in relative mode
  (`modulo-encoders.md`).
- **Never on an enabled axis**: `AxisEncoderDirectionInverse`, `AxisMotorDirectionInverse`. A
  direction mismatch makes a velocity-interface axis run away (`axis-parameters.md` →
  *Direction*).
- **Not to clear an error**: `AxisEnPositionLagMonitoring` FALSE, a larger `AxisMaxPosLagValue`
  or `AxisMaxPosLagFilterTime`, monitoring switched off by any other name. A run-time write
  is the same as switching it off in XAE (rule 8).
- **Tuning** (`AxisPositionControlKv`, `AxisSlaveCouplingControlKcp`, ...): only by the
  commissioning engineer, only on an axis whose loop the NC closes (rule 6), with a recording
  before and after.
- **Configuration only**: *Data Persistence*. It is in the enum (`AxisEnDataPersistence`),
  but XAE will not download it online and it takes effect with an activation
  (`config-changes.md`). Don't expect a run-time write to switch it.

## When the code must write parameters

Write it as reviewed PLC code (**twincat-st**), not as something the agent runs:

- write on an event (a recipe change, a mode switch), never every cycle; each persistent
  write is a write to the NC's start-up data;
- read the old value first, log old and new, and write it back when the mode ends if the
  change was meant to be temporary;
- check the axis state the change needs (standstill, disabled) before `Execute`;
- say in the code and the machine documentation which parameters the application owns, so
  nobody "fixes" them in XAE and wonders why they come back.
