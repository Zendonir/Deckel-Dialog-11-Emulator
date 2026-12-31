# Dialog 11 Emulator

[Deutsch](README.md) · **English**

The Dialog 11 CNC control on a PC: your own firmware (V7.07 or V4.274B) runs on emulated boards, with screen, operator
panel and a machine that moves in 3D. It is operated in the browser, on Windows and Linux.

![The emulator running a program](docs/img/en/run.png)

**[Download the setup for Windows](https://github.com/Zendonir/Deckel-Dialog-11-Emulator/raw/main/download/Dialog-11-Emulator_Setup.exe)**
(Windows 10/11, 64 bit)

**No firmware included.** Use the EPROM contents of your own control. Not a product of, and not affiliated with, the
makers of the control or the machine; names are used for description only.

[Features](#features) · [Install](#install) · [Set up](#set-up) · [Operate](#operate) · [Mods](#firmware-mods) ·
[COM port](#virtual-com-port) · [Command line](#command-line) · [Structure](#structure) · [Limits](#limits) ·
[Help](#if-something-does-not-work)

## Features

- Write, change and run **programs**; the path appears in the 3D view
- **Move by hand**, reference travel, switch spindle and coolant, change feed and speed
- Edit **tools, zero points and parameters** as on the control; everything is kept after switching off
- Reads the **parameter file of the machine** (`.TAP`) by itself, without KD mode
- **Connect other PC programs** through a virtual COM port, as on the machine
- Try **firmware mods** and compare them with the original before burning an EPROM
- Switch single **PLC inputs** and look at the state of the control
- Both firmware versions side by side, each with its own memory

## Install

**Windows:** download and run the
[setup](https://github.com/Zendonir/Deckel-Dialog-11-Emulator/raw/main/download/Dialog-11-Emulator_Setup.exe). It brings
everything, Python included, and asks for administrator rights for the COM port only. It is not signed; if SmartScreen
appears, choose "More info" and "Run anyway".

**Linux:** get the repository and run `./start.sh`. It needs Python 3.9 or newer and, for the first start, a C++ compiler
(`sudo apt install g++`).

The browser opens with the page of the emulator. Keep the emulator window open.

## Set up

![Set up page](docs/img/en/setup.png)

1. Drop the EPROM dumps on the field, one by one or as ZIP. Known contents are recognised and sorted, the file name does
   not matter. Files that do not belong here are skipped. If an unknown content fits a missing chip, the page asks
   for its place. The page shows what is still needed for the start.
2. If you have it, add the parameter file of the machine (`.TAP`). It must fit the firmware version.
3. **Switch on.** The first time the parameter file is read, this takes some minutes.

From then on the saved state counts. **Switch on, read parameters again** reads a changed file; programs and tools in the
emulator are gone afterwards. Without a `.TAP` the control starts with an empty memory.

EPROMs needed:

| Folder | Board | EPROMs |
|---|---|---|
| `NPP` | main processor | 12 × 128 KiB (V4.274B: 16) |
| `NGE` | graphics | 12 × 64 KiB |
| `NRP` | axis control | 2 × 64 KiB (V4.274B: 4) |
| `NSI` | interfaces | 4 × 64 KiB |
| `NBP` | operator panel | 1 × 16 KiB |
| `NPC` | PLC processor | 2 × 32 KiB |
| `NPM` | PLC program of the machine | 2 × 32 KiB |

All files are in the repository on Linux and in `%LOCALAPPDATA%\Dialog 11 Emulator` on Windows (start menu: data folder).
You can also place them yourself: EPROM dumps in `firmware/`, one folder per chip, the `.TAP` in `machine/`.

## Operate

### The page

| Part | |
|---|---|
| Screen | the picture of the control; below it **F1–F8**, the softkeys |
| Keys | with the mouse or the PC keyboard; Shift acts on the next key |
| Key switch | RUN for operation, KD for service |
| Drives | **I** on, **0** off |
| Axes, spindle, coolant | act while the key is held |
| Knobs | feed, rapid and spindle; click or mouse wheel |
| NC Start, Stop | start the program; Stop halts it, Start continues |
| 3D view | machine and path, turn and zoom with the mouse; top left the scales and the display of the control |
| Move by hand | moves an axis as if someone turned the handwheel |
| PLC inputs, state | can be opened at the bottom |

The page follows the language of the browser (German or English). The control itself is switched with softkey 1 on its
start screen.

### First run

1. **Switch on** and wait for the screen, about 40 s of machine time.
2. **Drives I**.
3. Reference travel: softkey 8, softkey 1, then for each axis softkey 1, 2, 3 and **NC start**. The axis values turn green.

   ![Reference travel done](docs/img/en/reference.png)
4. Write a program: **Prog.**, softkey 1, number, Enter, then block by block.

   ![Program on the screen](docs/img/en/program.png)
5. Run it: **Prog.lauf**, softkey 5, program number, Enter until the axes appear again, then **NC start**.
6. **Switch off and save** keeps programs, tools and parameters in `data/`. Close the emulator window only after that.
   Ctrl+C in the window saves as well.

## Firmware mods

Drop packages of the [firmware modder](https://zendonir.github.io/Deckel-Dialog-11-Firmware-Mod/) on the field under
**Set up** and tick them. The files in `firmware/` stay unchanged, every mod has its own saved state.

![Control with mods](docs/img/en/mod.png)

`python -m d11 check --mod package.zip` starts original and mod side by side and shows the differences.

## Virtual COM port

Other programs talk to the control in the emulator as to the machine at "device 1". Choose it under **Set up**:

- **Windows:** the setup installs the COM port (option "COM port for other programs"), otherwise click **Set up COM
  port**. This loads the USB driver [usbip-win2](https://github.com/vadimgrn/usbip-win2), signed by Microsoft, once;
  Windows asks for administrator rights. After switching on, the COM number is shown at the top. Open exactly this port
  in the other program. It exists while the emulator window is open.
- **Linux:** enter `pty`, the other program opens `data/serial`.
- **Programs with TCP:** enter a port number such as `8124`, the other program connects to `127.0.0.1`.

The speed is that of 9600 baud and can be changed; data bits and parity of the program do not matter. For programs on the
PC only, not for a cable to the machine.

## Command line

In the repository:

| Command | |
|---|---|
| `python -m d11` | operate in the browser |
| `python -m d11 --version 4.274B` | choose the firmware version |
| `python -m d11 --mod package.zip` | start with a mod package |
| `python -m d11 --serial pty` | with a virtual COM port |
| `python -m d11 --fast` | as fast as the PC can |
| `python -m d11 scan` | shows which EPROMs are recognised and what is missing |
| `python -m d11 import` | read the parameters again |
| `python -m d11 check --mod package.zip` | compare original and mod |
| `python -m d11 shot picture.png` | start and save the screen |

For own scripts and AI assistants there is a Python and an HTTP interface: [AGENTS.md](AGENTS.md).

## Structure

Every board has its own processor and runs the unchanged firmware. All boards run in the same time steps of 250 µs and
exchange their data through the common memory.

| Board | Task | Emulated |
|---|---|---|
| NPP | main processor | 68020, timers, clock |
| NGE | graphics | 68000, graphics controller HD63484, picture memory |
| NRP | axis control | 68000, timer, setpoint output, measuring systems |
| NSI | interfaces | 68000, serial ports |
| NPC | PLC | Z8002 with the PLC program of the machine |
| NBP | operator panel | 6809, keys and switches |
| Machine | | drives, axes, spindle, gearbox as simple models |

Other machine or other PLC program: inputs and axes can be adapted in `machine/config.json`, see
[machine/LIESMICH.md](machine/LIESMICH.md).

## Limits

- A result in the emulator does not replace a test on the machine. Times are approximate, the machine is simplified.
- At most as fast as the real control (except with `--fast`), slower on weak PCs. The current speed is shown at the top.
- The defaults suit three axes with a shift gearbox.
- No connection to a real machine.
- So far the Windows setup is tested with Wine only, the COM port only with the USB driver of Linux.

## If something does not work

| | |
|---|---|
| **Switch on** is grey | **Set up** shows which EPROMs are missing. |
| Settings are locked | **Switch off and save** first. |
| The screen stays black | Wait for about 40 s of machine time, longer at low speed. |
| Axes do not move | **Drives I** pressed? Key switch at RUN? |
| The path is mirrored | **Flip direction** for the axis below the 3D view. |
| No 3D view | The browser needs WebGL; the axis values are shown anyway. |
| Parameters do not fit | Does the `.TAP` belong to this firmware version? Then **Switch on, read parameters again**. |

## Licence

[MIT](LICENSE), licence texts of the libraries: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
