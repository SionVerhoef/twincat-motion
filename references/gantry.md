# Gantry: two motors on one mechanical axis

A gantry here is one mechanical axis driven by two motors, one on each side, that must stay
square: a portal's two Y rails, a lifting beam on two screws. On classic NC with `Tc2_MC2` it
is two NC axes, each with its own drive and encoder, coupled in software. What is not on this
page: a Cartesian portal driven through a kinematic transformation (TF511x), CNC gantry
axes (TF5200), and MC3 (`out-of-scope.md`).

Nothing on this page has been run, not even on a simulated axis. It is built from the
`Tc2_MC2`, NC PTP and AX5000 system documentation and from what `coupling.md` observed on
gear couplings (sim, 4024.55). Report at that precision.

## The NC way: a 1:1 gear coupling

One side is the master and is the only axis the application commands. The other is coupled
to it with `MC_GearIn`, ratio 1 (`RatioNumerator` 1, `RatioDenominator` 1). If the second
motor is mounted mirrored, invert it in its own encoder and drive parameters
(`axis-parameters.md` → *Direction*) rather than coupling at −1, so both axes count the same
way and their positions can be compared. Everything in `coupling.md` → *Gearing* applies, and
four points matter more on a gantry:

- **Both axes need their own `MC_Power`**, and both must be enabled before the coupling.
  Enable, couple, then move; on the way out, stop, then disable both.
- **Couple at standstill.** `MC_GearIn` couples with whatever offset the two sides have at
  that moment and keeps it. Coupling does not square the gantry; check the skew before you
  couple (below).
- **Protect the slave from stray commands.** With *Allow motion commands to slave axis* TRUE,
  any move or halt that points at the slave decouples it silently and runs (`coupling.md` →
  *The slave is protected*). On a gantry that is one side moving alone. FALSE turns the same
  PLC mistake into an error (0x4B08 on a move, 0x4267 on a halt). XAE 4024.55 writes TRUE
  into every new axis, so check the slave's file with `axis_xti.py show` and say what is
  set. Whether to clear it is the engineer's decision; give the trade-off.
- **Read `ST_AxisStatus.Coupled` on the slave**, not `MC_GearIn.InGear`, to know the gantry
  is still coupled (`coupling.md`). Refuse master moves while it is FALSE.

**Velocity-interface drives: Kcp.** The NC controller parameters include *Slave coupling
control: Proportional Factor Kcp* (`MC_AxisParameter.AxisSlaveCouplingControlKcp`). On a
coupled slave it adds a P controller that works on the difference between the master's and
the slave's following error, pulling the two sides together. It acts only in the NC's own
position loop, so like Kv it does nothing on a CSP axis (`axis-parameters.md` → *First
question*). On a CSP pair the two drives each close their own loop on the same set point,
and only their tuning keeps them together.

**Other ways to build a gantry**, none of them this page's subject:

- one motor and a mechanical cross shaft: one NC axis, no skew control needed;
- a master/slave or torque-follower mode inside the drives: drive-specific, configured in
  the drive (**cia402-motion** for the CiA 402 side, the vendor's documentation for the rest);
- CNC (TF5200) or MC3, which have their own gantry functions (`out-of-scope.md`).

## Homing both sides

A gantry is homed so that **both** sides know their position and the beam is square. Ask
what the machine has: a reference sensor on each side, one sensor only, or absolute encoders.

**A sensor on each side.** The AX5000 system documentation describes this sequence for
coupled axes: couple side B to side A, home A (B follows), decouple; couple A to B, home B
(A follows), decouple; then bring both to a common position with the least travel (for
example the mean of the two), and couple for operation. Points to add when you propose it:

- the axis being homed is always the **master**; never home a coupled slave (`homing.md`).
  The NC allows homing a master with its slave coupled; how the slave behaves while the
  master's position reads as the homing placeholder (±1.0E10, `homing.md` → *The NC replaces
  the position*) has not been checked here. Try the sequence on two simulated axes first.
- the step that brings both sides to a common position moves **one side alone**. That is a
  squaring move: only with a person at the machine, at reduced velocity and torque, and only
  over a distance the mechanics are rated to take.
- home with the same homing mode, velocities and approach direction on both sides, or the
  two references are not comparable.

**One sensor.** Home the master with the slave coupled. The skew stays whatever it was when
the axes were coupled, so this squares nothing: it suits only a gantry that is squared some
other way (mechanically, or by a person with a procedure) before it is coupled.

**Absolute encoders on both sides.** No homing run (`homing.md` → *6. Absolute encoders*). Set
each side's offset at commissioning with the beam measured square, so both read the same
position. At every start, compare the two actual positions **before** coupling, and refuse
to couple or move when they differ by more than the allowed skew. Retain data matters as on
any absolute axis.

## Skew: watching the difference

The NC has no position-difference monitor for a gear coupling, as far as the `Tc2_MC2` and NC
PTP documentation shows. What does watch it:

- **Each side's position-lag monitoring.** Coupled 1:1, both set positions move together, so
  the skew changes only by the difference of the two lags, and lag monitoring on both axes
  bounds that change to roughly the sum of the two windows. It does not catch a skew that was
  already there at coupling. Never switch it off on either side (rule 8).
- **The slave's velocity window** (*Other Settings* > *Velocity Window* and *Filter Time for
  Velocity Window*): an error when the coupled slave's velocity deviates from what the
  coupling asks of it by more than the window, for longer than the filter time.
- **A PLC check** of the actual positions, with the offset recorded when the gantry was square:
  `skew := (ActPos_A − ActPos_B) − SquareOffset`. Stop the master with `MC_Halt` (the slave
  follows) when it passes a warning limit, and raise an alarm that blocks motion. Size the
  limit from what the mechanics can take, and say where the number came from.

None of these is a safety function. If racking the gantry can hurt someone or break the
machine in a dangerous way, the protection belongs to the safety design and the mechanics
(`boundaries.md`).

## A fault on one side

**In the NC.** An error on either axis of a coupled pair reaches the other. *Error Propagation
Mode* (*Other Settings*; `MC_AxisParameter.AxisErrorPropagationMode`) decides when:

- `INSTANTANEOUS`: at once; the other axis gets a follow-on error (0x42A0, look it up with
  the tool) and the NC stops the group.
- `DELAYED`: held back for the *Error Propagation Delay*, so the PLC can react first, for
  example by decoupling the faulty slave so the rest keeps running.

On a gantry, `DELAYED` and decoupling are the wrong reaction: the two sides must stop
together. Withdrawing `MC_Power` from the axis in error puts every other axis of the group
into 0x42A0 at once. In all cases fix the **first** error, on the axis that raised it, then
`MC_Reset` both.

**In the drives.** Each drive's own fault reaction acts on its own motor only. If one drive
faults and coasts, or ramps with its own deceleration, while the NC brakes the other side
along its ramp, the two sides stop on different paths and the beam skews. Find out what both
drives do on a fault and propose making them match (on a CoE drive the fault reaction,
0x605E, and quick stop settings: **cia402-motion**; on an AX8000, `axis-parameters.md`). STO
on one side only, a holding brake on one side, and how a gantry stops on an E-stop are
safety-design questions: diagnose and name them, never bridge them (`boundaries.md`).

## Checklist for a gantry question

1. Which side is the master, and is the slave coupled now (`Coupled`, `CoupleState`)?
2. Who closes the position loop on each side (rule 6)? Same answer on both?
3. Motion commands allowed on the slave? Anything in the PLC that points a motion block at it?
4. How was it homed, and is the square offset recorded?
5. What stops both sides together on a fault: NC error propagation, drive fault reactions?
