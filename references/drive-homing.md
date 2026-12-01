# Worked example: an NC axis on a CiA 402 drive that homes itself

Homing option 5 of `homing.md`, worked through. The axis is a TwinCAT NC axis (`Tc2_MC2`) on
an EtherCAT CiA 402 drive in cyclic synchronous position (CSP, mode 8). To home, the drive
runs its own homing method in homing mode (6), then the axis goes back to CSP under the NC.

**Status: a design, not a tested one.** Nothing on this page has run, not even on a simulated
axis: a simulated NC axis has no CiA 402 drive behind it, so the sequence cannot be tried
without real hardware. The ST below passes twincat-st's `st_review.py --pedantic` (v0.6.0)
with no findings, together with the templates it calls; it has not been compiled. Points that
need checking on your build and drive are listed at the end. Run the first homing at reduced
speed, torque and travel, with a hand on the stop. Homing is not safe homing (`boundaries.md`).

**Who owns what.** The drive side (the method in 0x6098, homing speeds and acceleration, the
home offset 0x607C, statusword bits 13/12/10, the state machine and the rules for switching
modes) belongs to **cia402-motion**. Device facts (does this drive have mode 6, is 0x6060 in
its PDOs) belong to **ethercat-esi**. This page covers the TwinCAT side: who writes the
controlword when, how the links are set up, which `Tc2_MC2` calls bring the NC back in step,
and what to watch out for.

**Check that the drive has a homing mode first.** Not every CiA 402 drive does. Beckhoff's own
EL72x1 (in DS402) and AX8000 support only the cyclic modes, so the master homes them
(cia402-motion's Beckhoff vendor notes): use options 1 to 4 of `homing.md` for those. SoE
drives are not covered here. If the drive has no mode 6, or the hand-over below is more than the
machine needs, homing in the NC is the simpler option.

## Why the NC cannot simply stay in charge

- **No `Tc2_MC2` block starts a drive's homing mode.** `MC_Home` runs the NC's own sequence
  or sets a state (`homing.md`, option 2). The NC has an output for 0x6060 in its drive
  process image, but nothing in `Tc2_MC2` asks it for 6.
- **The NC writes the whole controlword every cycle.** Homing starts on a rising edge of
  controlword bit 4 and needs bit 4 held high until it ends. In CSP bit 4 has no meaning, and
  `Tc2_MC2` has no call that sets it. Someone else has to write 0x6040 for the run.
- **An enabled NC axis trips while the drive moves on its own.** In mode 6 the drive ignores
  the target position. The NC's set position stays where it was while the actual position
  (from 0x6064) moves, so the lag grows until position-lag monitoring stops the axis with
  0x4550. The NC then drops the enable and the homing run is interrupted. Switching lag
  monitoring off for the run would work, but it removes the guard for the duration; rule 8
  of `SKILL.md` is about exactly that kind of shortcut. **Disable the NC axis for the run
  instead.** A disabled axis is not position-controlled, so lag monitoring does not apply
  (expected; check on your build).

## The design: the PLC holds the controlword for the run, and only then

The PLC sits between the NC and the drive for 0x6040 and 0x6060. Outside a homing run it
passes the NC's controlword through unchanged and writes 8 to 0x6060; during a run it writes
its own. **There is one writer per object at all times**: the drive's 0x6040 and 0x6060 are
linked to PLC outputs only. This is not the "two writers" fault that `boundaries.md` warns
about: the NC's controlword no longer reaches the drive directly, it goes through the PLC.

Links in the I/O tree, changed from what XAE sets up when the axis is linked to the drive:

| Drive object | Usual link | In this design |
|---|---|---|
| 0x6040 controlword (RxPDO) | NC axis drive outputs (`nCtrl1`, `nCtrl2`) | PLC output `nControlword` |
| (the NC's controlword output) | the drive's 0x6040 | PLC input `nNcControlword`, linked the same way it was linked to the drive |
| 0x6060 modes of operation (RxPDO) | NC output `nCtrl5`, or not mapped and set in the start-up list | PLC output `nModeOfOp`; the NC's `nCtrl5` stays unlinked |
| 0x607A target position | NC `nDataOut1` | unchanged |
| 0x6041 statusword (TxPDO) | NC `nState1`, `nState2` | unchanged, and also PLC input `nStatusword` |
| 0x6061 modes of operation display | NC `nState5` | unchanged, and also PLC input `nModeDisplay` |
| 0x6064 position actual value | NC encoder input | unchanged |

The NC's drive interface names come from the TF50x0 page on the drive process image (source
below). An I/O input can feed more than one variable; an output has one source. If your XAE
build will not link 0x6041 or 0x6061 a second time, pass them through the PLC as well.

0x6060 and 0x6061 must be in the PDO assignment, because the mode changes at runtime
(cia402-motion, PDO mapping). An unlinked 0x6060 goes out as 0, which on many drives means "no
mode". The method, homing speeds, acceleration and home offset (0x6098, 0x6099, 0x609A, 0x607C)
do not change between runs: put them in the drive's start-up list (CoE init commands) with the
values from the drive's manual.

## The sequence

| # | Who writes 0x6040 | What happens |
|---|---|---|
| 1 | NC | The axis is enabled and at rest, nothing else commands it. Clear the NC's homed state (`MC_Home`, `MC_ResetCalibration`), so a failed run leaves the axis "not homed". |
| 2 | NC | `MC_Power.Enable` FALSE. Wait for `MC_Power.Status` FALSE and the drive out of Operation enabled. The NC is now out of the loop. |
| 3 | PLC | Shutdown (0x0006) and 0x6060 = 6. Wait until 0x6061 reads 6 and the drive is in Ready to switch on. |
| 4 | PLC | Switch on (0x0007), then Enable operation (0x000F): the drive is enabled in homing mode and holds still. |
| 5 | PLC | Bit 4 high (0x001F), held until the drive reports completed (bits 13/12/10 = 0/1/1) or an error (bit 13), with a timeout over the whole run. |
| 6 | PLC | Disable operation (0x0007, bit 4 low): the drive goes to Switched on, no torque. |
| 7 | PLC | 0x6060 = 8. Wait until 0x6061 reads 8. |
| 8 | NC | The PLC passes the NC's controlword through again. `MC_Power.Enable` TRUE: the NC enables the drive the way it does at every start, with the target position taken from the actual one (expected: see *Not verified*). |
| 9 | NC | `MC_SetPosition` with `Options.ClearPositionOffset` (below). Needs 4024.51 and `Tc2_MC2` 3.3.56; on older builds delete this step, in the code too. |
| 10 | NC | `MC_Home` with `MC_ForceCalibration`: the NC's homed state is set, the position does not change. |

After an error or a timeout in step 5, bit 4 goes low first (the drive ends its run and stops
by its own rules), then steps 6 and 7 run and the axis stays not homed and disabled until the
caller acknowledges. If the drive faults while the PLC holds the controlword, the PLC hands the
controlword back at once; the fault is then cleared through the NC as usual (`MC_Reset`).

**Why step 6 goes through Switched on.** Returning to CSP while the drive is in Operation
enabled is where the jump happens: the moment 0x6061 reads 8, the drive follows 0x607A, and
whatever the NC is sending there is not the new actual position. In Switched on the drive
produces no torque, so the mode switch is harmless, and the NC's ordinary enable in step 8
brings it back with target equal to actual (cia402-motion: target = actual before Operation
enabled). The cost is a short drop of torque between steps 6 and 8. On a vertical axis that
means the brake: check what the drive does with its brake on Disable operation before you use
this sequence there.

## Getting the NC position right after the drive has set its zero

The NC reads 0x6064 continuously, also while it is disabled. When the drive sets its new zero,
0x6064 jumps, and the NC's actual position jumps with it: **the drive's homing is the
reference, and the NC follows it without any `Tc2_MC2` call.** What the NC adds on top is the
scaling, the encoder's offset parameter (*Position Bias* in XAE) and any offset a runtime
`MC_SetPosition` left behind. So:

- **Put the machine-zero offset in one place**, either the drive's home offset 0x607C or the
  encoder's offset parameter (a configuration change, `config-changes.md`), not both.
- **Drop runtime offsets.** From TwinCAT 3.1.4024.51 with `Tc2_MC2` 3.3.56, `MC_SetPosition`
  with `Options.ClearPositionOffset` TRUE removes the offset that earlier `MC_SetPosition` calls
  left, and returns the axis to its referenced coordinates; `Position` is not used. On older
  builds, leave the step out and never call `MC_SetPosition` on an axis whose zero the drive
  owns.
- **Don't set an absolute position afterwards** (`MC_SetPosition` absolute, or `MC_Home` with
  `MC_Direct`) unless you mean to replace the drive's reference. Both put the given value
  wherever the axis stands. That matches the drive's zero only if the axis stopped exactly on
  the home point, and where a drive stops after homing (on the home point, or wherever the
  home offset leaves it) varies between drives.
- **`MC_SetPosition` relative after drive homing** stacks a shift on top of the drive's
  reference: the reference drifts with every run.

Mark the axis homed with `MC_ForceCalibration`, as in `homing.md` option 1, or in your own
flag. The drive's "homing attained" bit never reaches `ST_AxisStatus.Homed` by itself. After a
restart an incremental axis is not homed; whether the drive kept its reference is a vendor and
encoder question (cia402-motion), and the NC flag is not retained anyway (`homing.md`, option 6).

## Points that trip people up

- **The jump on return to CSP**: see step 6. Never switch 0x6060 back to 8 while the drive is in
  Operation enabled and the NC is sending an old target.
- **0x6060 is the request, 0x6061 the answer.** Until 0x6061 reads 6, bit 4 does not mean
  "homing start"; until it reads 8, the drive is not following the target position. Wait for
  the display, with a timeout, every time (cia402-motion, mode switching).
- **A stale "completed".** A drive can still show the last run's homing attained (bit 12) for
  a few cycles after bit 4 rises, or keep it from an earlier homing. The example counts
  "completed" only after bit 12 has been seen at 0 in this run. A method that ends at once
  (35 or 37: the current position becomes home) may never show bit 12 at 0; check your drive
  and relax that check if needed.
- **Lag error while the drive moves on its own**: the reason the NC is disabled for the run.
  An NC that is enabled for the run will stop it with 0x4550 (`scripts/nc_error.py 0x4550`).
- **`MC_Halt` and `MC_Stop` cannot stop the run.** The NC is disabled. The stop for a run in
  progress is bit 4 low (the drive ends its run) or the drive's quick stop (cia402-motion).
  An emergency stop is the drive's STO wiring, which this sequence does not touch.
- **NC software limits do nothing during the run.** Only the drive's own limit switch inputs and
  its own settings protect the travel. Check them before the first run.
- **The PLC is now in the drive's enable path.** The NC's controlword reaches the drive only
  while the PLC task runs. A stopped PLC, a breakpoint or an exception freezes 0x6040 (or sets
  it to 0, depending on how the PLC handles its outputs on stop), and then disabling the axis in
  the NC no longer reaches the drive. Call the block every cycle, unconditionally, and check
  what your PLC does to its outputs when it stops.
- **The actual position jumps during the run.** Anything computed from `ActPos` (an HMI, zone
  checks, a software limit in the PLC) sees the drive moving and then the jump to its new zero.
  Gate it on the block's `bBusy`.

## ST

The step list as a block, in the shape of `templates/FB_HomeNc.TcPOU`: `FB_HomeDrive`, its
steps, a struct for the drive's words, and how a program wires it to `FB_Axis`. Error codes
`16#0001_03xx` are the block's own; any other code is the NC's.

```
{attribute 'qualified_only'}
{attribute 'strict'}
TYPE E_HomeDriveState :
(
    Idle        := 0,
    Unhome      := 10,   // NC: MC_Home MC_ResetCalibration, still enabled
    NcRelease   := 20,   // NC: MC_Power off, the drive leaves Op. enabled
    ModeHoming  := 30,   // PLC: 0x6060 = 6, Shutdown; wait 0x6061 = 6
    SwitchOn    := 40,   // PLC: Switch on
    EnableOp    := 50,   // PLC: Enable operation
    Homing      := 60,   // PLC: bit 4 held high until the drive is done
    Interrupt   := 65,   // PLC: bit 4 low after an error or a timeout
    Leave       := 70,   // PLC: Disable operation, to Switched on
    ModeCsp     := 80,   // PLC: 0x6060 = 8; wait 0x6061 = 8
    NcTakeOver  := 90,   // NC: its controlword again, MC_Power on
    ClearOffset := 100,  // NC: MC_SetPosition with ClearPositionOffset
    MarkHomed   := 110,  // NC: MC_Home MC_ForceCalibration
    Done        := 200,
    Error       := 900
) DINT;
END_TYPE
```

```
TYPE ST_HomeDriveIo :
STRUCT
    // inputs, copied in before the call
    nNcControlword   : UINT;     // the NC's controlword output
    nStatusword      : UINT;     // 0x6041
    nModeDisplay     : SINT;     // 0x6061
    // outputs, copied out after the call
    nControlword     : UINT;     // to 0x6040
    nModeOfOperation : SINT := 8; // to 0x6060
END_STRUCT
END_TYPE
```

```
FUNCTION_BLOCK FB_HomeDrive
VAR_INPUT
    bExecute   : BOOL;               // rising edge starts a run
    bNcReady   : BOOL;               // MC_Power.Status (FB_Axis.bReady)
    tTimeout   : TIME := T#60S;      // the drive's homing run
END_VAR
VAR_IN_OUT
    Axis       : AXIS_REF;
    stDrive    : ST_HomeDriveIo;     // the drive's words, every cycle
END_VAR
VAR_OUTPUT
    bNcPowerOn       : BOOL := TRUE; // AND into MC_Power.Enable
    bBusy            : BOOL;
    bDone            : BOOL;         // homed; holds until bExecute falls
    bError           : BOOL;
    nErrorID         : UDINT;        // NC code or cErr...
END_VAR
VAR
    eState       : E_HomeDriveState := E_HomeDriveState.Idle;
    eStatePrev   : E_HomeDriveState := E_HomeDriveState.Idle;
    bStepChanged : BOOL;
    bPlcOwnsCw   : BOOL;             // this block writes 0x6040
    bNcReleased  : BOOL;             // the NC axis is held disabled
    bStartSeen   : BOOL;             // bit 12 was 0 after bit 4 rose
    nCwPlc       : UINT;             // its controlword while it does
    nDriveState  : UINT;             // statusword AND 16#006F
    stSetPosOpt  : ST_SetPositionOptions;

    fbExecTrig   : R_TRIG;
    fbTimer      : TON;
    fbUnhome     : MC_Home;
    fbSetPos     : MC_SetPosition;
    fbMarkHomed  : MC_Home;
END_VAR
VAR CONSTANT
    cStepTime        : TIME := T#5S;           // every step but Homing
    cErrNotReady     : UDINT := 16#0001_0301;  // not enabled or moving
    cErrTimeout      : UDINT := 16#0001_0302;  // a step took too long
    cErrDriveFault   : UDINT := 16#0001_0303;  // drive in Fault
    cErrHoming       : UDINT := 16#0001_0304;  // statusword bit 13
    cErrInvalidState : UDINT := 16#0001_03FF;
END_VAR

Axis.ReadStatus();
fbExecTrig(CLK := bExecute);
nDriveState := stDrive.nStatusword AND 16#006F;

bStepChanged := (eState <> eStatePrev);
eStatePrev   := eState;
fbTimer(IN := bBusy AND NOT bStepChanged,
        PT := SEL(eState = E_HomeDriveState.Homing, cStepTime, tTimeout));

// The drive faulted while this block held its controlword: hand back.
IF bPlcOwnsCw AND ((stDrive.nStatusword AND 16#0008) <> 0) THEN
    nErrorID := cErrDriveFault;
    eState   := E_HomeDriveState.Error;
END_IF

CASE eState OF

    E_HomeDriveState.Idle:
        IF fbExecTrig.Q THEN
            nErrorID := 0;
            IF bNcReady AND Axis.Status.NotMoving THEN
                eState := E_HomeDriveState.Unhome;
            ELSE
                nErrorID := cErrNotReady;
                eState   := E_HomeDriveState.Error;
            END_IF
        END_IF

    E_HomeDriveState.Unhome:
        IF fbUnhome.Done THEN
            bNcReleased := TRUE;
            eState      := E_HomeDriveState.NcRelease;
        ELSIF fbUnhome.Error THEN
            nErrorID := fbUnhome.ErrorID;
            eState   := E_HomeDriveState.Error;
        ELSIF fbTimer.Q THEN
            nErrorID := cErrTimeout;
            eState   := E_HomeDriveState.Error;
        END_IF

    E_HomeDriveState.NcRelease:
        // Still the NC's controlword: wait until it has disabled the
        // axis and the drive has left Operation enabled (0x27).
        IF NOT bNcReady AND (nDriveState <> 16#0027) THEN
            eState := E_HomeDriveState.ModeHoming;
        ELSIF fbTimer.Q THEN
            nErrorID := cErrTimeout;
            eState   := E_HomeDriveState.Error;
        END_IF

    E_HomeDriveState.ModeHoming:
        IF (stDrive.nModeDisplay = 6) AND (nDriveState = 16#0021) THEN
            eState := E_HomeDriveState.SwitchOn;   // Ready to switch on
        ELSIF fbTimer.Q THEN
            nErrorID := cErrTimeout;
            eState   := E_HomeDriveState.Error;
        END_IF

    E_HomeDriveState.SwitchOn:
        IF nDriveState = 16#0023 THEN
            eState := E_HomeDriveState.EnableOp;   // Switched on
        ELSIF fbTimer.Q THEN
            nErrorID := cErrTimeout;
            eState   := E_HomeDriveState.Error;
        END_IF

    E_HomeDriveState.EnableOp:
        IF nDriveState = 16#0027 THEN
            bStartSeen := FALSE;
            eState     := E_HomeDriveState.Homing; // Operation enabled
        ELSIF fbTimer.Q THEN
            nErrorID := cErrTimeout;
            eState   := E_HomeDriveState.Leave;
        END_IF

    E_HomeDriveState.Homing:
        // A drive may still show the last run's "completed" for a few
        // cycles: count completion only after bit 12 has been 0.
        IF (stDrive.nStatusword AND 16#1000) = 0 THEN
            bStartSeen := TRUE;
        END_IF
        IF bStartSeen AND ((stDrive.nStatusword AND 16#3400) = 16#1400) THEN
            eState := E_HomeDriveState.Leave;      // completed
        ELSIF (stDrive.nStatusword AND 16#2000) <> 0 THEN
            nErrorID := cErrHoming;
            eState   := E_HomeDriveState.Interrupt;
        ELSIF fbTimer.Q THEN
            nErrorID := cErrTimeout;
            eState   := E_HomeDriveState.Interrupt;
        END_IF

    E_HomeDriveState.Interrupt:
        // Bit 4 low ends the drive's run; wait for "interrupted"
        // (bits 13 12 10 = 0 0 1) or the step time.
        IF ((stDrive.nStatusword AND 16#3400) = 16#0400) OR fbTimer.Q THEN
            eState := E_HomeDriveState.Leave;
        END_IF

    E_HomeDriveState.Leave:
        IF nDriveState = 16#0023 THEN
            eState := E_HomeDriveState.ModeCsp;    // Switched on
        ELSIF fbTimer.Q THEN
            IF nErrorID = 0 THEN
                nErrorID := cErrTimeout;
            END_IF
            eState := E_HomeDriveState.Error;
        END_IF

    E_HomeDriveState.ModeCsp:
        IF (stDrive.nModeDisplay = 8) AND (nErrorID = 0) THEN
            bNcReleased := FALSE;                  // MC_Power on again
            eState      := E_HomeDriveState.NcTakeOver;
        ELSIF stDrive.nModeDisplay = 8 THEN
            eState := E_HomeDriveState.Error;      // after Interrupt
        ELSIF fbTimer.Q THEN
            IF nErrorID = 0 THEN
                nErrorID := cErrTimeout;
            END_IF
            eState := E_HomeDriveState.Error;
        END_IF

    E_HomeDriveState.NcTakeOver:
        IF bNcReady THEN
            eState := E_HomeDriveState.ClearOffset;
        ELSIF fbTimer.Q THEN
            nErrorID := cErrTimeout;
            eState   := E_HomeDriveState.Error;
        END_IF

    E_HomeDriveState.ClearOffset:
        IF fbSetPos.Done THEN
            eState := E_HomeDriveState.MarkHomed;
        ELSIF fbSetPos.Error THEN
            nErrorID := fbSetPos.ErrorID;
            eState   := E_HomeDriveState.Error;
        ELSIF fbTimer.Q THEN
            nErrorID := cErrTimeout;
            eState   := E_HomeDriveState.Error;
        END_IF

    E_HomeDriveState.MarkHomed:
        IF fbMarkHomed.Done THEN
            eState := E_HomeDriveState.Done;
        ELSIF fbMarkHomed.Error THEN
            nErrorID := fbMarkHomed.ErrorID;
            eState   := E_HomeDriveState.Error;
        ELSIF fbTimer.Q THEN
            nErrorID := cErrTimeout;
            eState   := E_HomeDriveState.Error;
        END_IF

    E_HomeDriveState.Done:
        IF NOT bExecute THEN
            eState := E_HomeDriveState.Idle;
        END_IF

    E_HomeDriveState.Error:
        // An error while the NC was released keeps MC_Power off until
        // bExecute falls: check 0x6061 = 8 before enabling again.
        IF NOT bExecute THEN
            bNcReleased := FALSE;
            eState      := E_HomeDriveState.Idle;
        END_IF

ELSE
    nErrorID := cErrInvalidState;
    eState   := E_HomeDriveState.Error;
END_CASE

// Who writes 0x6040 and 0x6060 this cycle.
bPlcOwnsCw := (eState = E_HomeDriveState.ModeHoming)
              OR (eState = E_HomeDriveState.SwitchOn)
              OR (eState = E_HomeDriveState.EnableOp)
              OR (eState = E_HomeDriveState.Homing)
              OR (eState = E_HomeDriveState.Interrupt)
              OR (eState = E_HomeDriveState.Leave)
              OR (eState = E_HomeDriveState.ModeCsp);
CASE eState OF
    E_HomeDriveState.ModeHoming:
        nCwPlc := 16#0006;          // Shutdown
    E_HomeDriveState.EnableOp, E_HomeDriveState.Interrupt:
        nCwPlc := 16#000F;          // Enable operation, bit 4 low
    E_HomeDriveState.Homing:
        nCwPlc := 16#001F;          // the same plus bit 4: homing start
ELSE
    nCwPlc := 16#0007;              // Switch on / Disable operation
END_CASE
stDrive.nControlword := SEL(bPlcOwnsCw, stDrive.nNcControlword, nCwPlc);
IF bPlcOwnsCw AND (eState <> E_HomeDriveState.ModeCsp) THEN
    stDrive.nModeOfOperation := 6;          // homing
ELSE
    stDrive.nModeOfOperation := 8;          // CSP
END_IF
bNcPowerOn := NOT bNcReleased;

// Commanded blocks below the CASE, every scan.
stSetPosOpt.ClearPositionOffset := TRUE;   // Tc2_MC2 3.3.56 or later
fbUnhome(Axis := Axis,
         Execute := (eState = E_HomeDriveState.Unhome),
         HomingMode := MC_HomingMode.MC_ResetCalibration);
fbSetPos(Axis := Axis,
         Execute := (eState = E_HomeDriveState.ClearOffset),
         Position := 0.0,           // not used with ClearPositionOffset
         Options := stSetPosOpt);
fbMarkHomed(Axis := Axis,
            Execute := (eState = E_HomeDriveState.MarkHomed),
            HomingMode := MC_HomingMode.MC_ForceCalibration);

bBusy  := (eState <> E_HomeDriveState.Idle)
          AND (eState <> E_HomeDriveState.Done)
          AND (eState <> E_HomeDriveState.Error);
bDone  := (eState = E_HomeDriveState.Done);
bError := (eState = E_HomeDriveState.Error);
END_FUNCTION_BLOCK
```

The program: `FB_Axis` owns `MC_Power`, and the homing block vetoes its enable through
`bNcPowerOn`. The `AT %I*` / `%Q*` variables are linked as in the table above.

```
PROGRAM PRG_DriveHomeExample
VAR
    Axis             : AXIS_REF;      // linked to the NC axis
    nNcControlword AT %I* : UINT;     // from the NC's controlword output
    nStatusword    AT %I* : UINT;     // 0x6041, also linked to the NC
    nModeDisplay   AT %I* : SINT;     // 0x6061, also linked to the NC
    nControlword   AT %Q* : UINT;     // to 0x6040
    nModeOfOp      AT %Q* : SINT;     // to 0x6060

    bPowerOn         : BOOL;          // the machine's own enable
    bHomeCmd         : BOOL;          // e.g. an HMI button
    stDrive          : ST_HomeDriveIo;
    fbAxis           : FB_Axis;
    fbDriveHome      : FB_HomeDrive;
    bError           : BOOL;          // one error for the HMI
    nErrorID         : UDINT;
END_VAR

fbAxis(bPowerOn := bPowerOn AND fbDriveHome.bNcPowerOn, Axis := Axis);

stDrive.nNcControlword := nNcControlword;
stDrive.nStatusword    := nStatusword;
stDrive.nModeDisplay   := nModeDisplay;
fbDriveHome(bExecute := bHomeCmd,
            bNcReady := fbAxis.bReady,
            Axis := Axis,
            stDrive := stDrive);
nControlword := stDrive.nControlword;   // every cycle, whatever the state
nModeOfOp    := stDrive.nModeOfOperation;

bError := fbAxis.bError OR fbDriveHome.bError;
IF fbAxis.bError THEN
    nErrorID := fbAxis.nErrorID;
ELSIF fbDriveHome.bError THEN
    nErrorID := fbDriveHome.nErrorID;
ELSE
    nErrorID := 0;
END_IF
END_PROGRAM
```

## Not verified

None of these has been checked on hardware or in a simulation. Each one matters to the design.

- That XAE lets the NC's controlword output be linked to a PLC input, and 0x6041 and 0x6061 to
  both the NC and the PLC.
- What controlword the NC sends while the axis is disabled, and that it does not raise an
  error while the drive is in Operation enabled under the PLC's controlword.
- That NC lag monitoring stays quiet on a disabled axis while the drive moves.
- That `MC_Power` re-enables the drive with the target position taken from the new actual
  position, so the axis does not jump (record 0x607A and 0x6064 around step 8, twincat-scope).
- `ClearPositionOffset` together with a drive that has just moved its zero, and whether it
  also touches the encoder's offset parameter (the documentation says only `MC_SetPosition`
  offsets).
- The drive side: its homing bits, its brake on Disable operation, how it stops when bit 4
  falls. That is cia402-motion's and the drive manual's.

Sources (TwinCAT documentation, read 2026-11-30, restated): TF50x0 NC PTP, *Drive process image
of an axis*, https://infosys.beckhoff.com/content/1033/tf50x0_tc3_nc_ptp/10650598155.html;
`Tc2_MC2` `MC_SetPosition`, https://infosys.beckhoff.com/content/1033/tcplclib_tc2_mc2/70052491.html,
and `ST_SetPositionOptions`, https://infosys.beckhoff.com/content/1033/tcplclib_tc2_mc2/12942514571.html.
