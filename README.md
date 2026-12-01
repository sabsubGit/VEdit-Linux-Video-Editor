# vedit

A small video editor for Linux. You import files, cut them, and export the
result.

vedit reads any file your ffmpeg can read. It exists because DaVinci Resolve's
free Linux build cannot open H.264 video with AAC audio in an MP4, which is what
most cameras, phones and screen recorders produce.

## Requirements

- Python 3.11 or newer
- `ffmpeg` and `ffprobe` on your `PATH`
- PySide6, PyAV and NumPy, which the install step below fetches

vedit uses an NVIDIA GPU to make proxies and offers NVENC export presets when
your ffmpeg has the encoder. It runs without one.

## Install

```bash
python3 -m venv .venv
.venv/bin/pip install -e .
```

Use `".[dev]"` in place of `.` if you also want to run the tests.

pip cannot install `ffmpeg` or `ffprobe`. Install them with your distribution's
package manager.

## Run

```bash
.venv/bin/python -m vedit
```

Name a project file to open it at startup.

```bash
.venv/bin/python -m vedit ~/Videos/holiday.vedit
```

This command adds vedit to your application launcher with its icon, and makes
`.vedit` files open in it.

```bash
.venv/bin/python -m vedit --install-desktop
```

It writes a launcher entry, the icons and the file type into `~/.local/share`
and needs no root. `--uninstall-desktop` removes them. The launcher entry starts
vedit with the Python that ran the install, so run the command again if you move
or recreate the virtual environment.

## The four pages

### Media

The left side lists the project's own media and any folders you add with Add
Folder. A folder opens as a grid of thumbnails, and vedit imports nothing from
it. It makes a thumbnail only for the tiles on screen. It makes the proxy,
waveform and filmstrip for a clip when you drag that clip onto the timeline or
double-click it.

Files you drop on the page are imported at once. A folder you drop is added to
the list.

A short timeline under the browser takes drops, so you can place a shot without
changing page. `Delete` and `Backspace` work on that timeline. With the project
media list focused, `Delete` removes media from the project.

### Edit

The Edit page has a viewer, a tool strip and a timeline with three video lanes
and three audio lanes. Video clips show a filmstrip and audio clips show a
waveform. A chain mark shows that a clip is still linked to its picture or
sound.

The tool strip holds four tools (Select, Cut, Reframe, Zoom), then Title and
Dissolve, then the Snap and Thumbnails switches, then Fit. The Edit menu has the
same commands.

### Audio

The Audio page shows the same timeline with only its audio lanes, drawn twice as
tall. A mixer along the bottom gives each lane a fader in dB, mute, solo and a
peak meter, and adds a master fader. The export uses the levels you set here.

### Render

Pick a format, a quality, a size and a destination, then add the job to the
queue.

## Projects

### Start page

vedit opens on a start page with New Project, Open Project and the projects you
saved or opened recently, newest first. One click opens a project.
`File > Open Recent` has the same list, and `View > Start Page` returns to the
page.

A project whose file has moved stays in the list, marked as not found, until you
remove it. The file may be on a drive that is not connected.

### Size and frame rate

The first clip you put on an empty timeline sets the project's size and frame
rate. A vertical 60 fps phone clip makes a vertical 60 fps project, and the
status bar reports the change. A still image never sets them.

`File > Project Settings` changes both by hand. You can change the size at any
time. You can change the frame rate only while the timeline is empty, because
vedit counts every cut in frames at that rate.

### Saving and autosave

`Ctrl+S` saves, and a "Saved" note appears at the top of the window for about
two seconds.

vedit writes unsaved work to `~/.local/state/vedit/recovery/` every 15 seconds.
It never writes over your project file. If vedit does not close properly, the
next launch offers the work back.

vedit logs unhandled errors and every edit to `~/.local/state/vedit/vedit.log`.
A failed render records its full ffmpeg command and output there.

### Missing media

If a file the project uses has moved, its clips stay on the timeline in red,
marked Offline, and play as a gap. `File > Relink Missing Media` searches a
folder for every missing file by name. Right-click an offline clip to locate one
file by hand, and vedit also looks beside it for the others.

A project stores each path relative to the project file as well. If you move a
project folder together with its footage, it reopens with nothing missing.

### Preview frame rate

`View > Preview Frame Rate` limits how often the viewer draws a new picture
during playback. The choices are full, 30, 24, 15 and 10 fps. The setting does
not change the sound or the export, and vedit remembers it.

## Editing

### Tools

A tool stays selected until you pick another or press `Esc`, and the status bar
says what the mouse does while you hold it.

- Cut shows scissors on the timeline and a line where the cut would land. Click
  to cut every lane there.
- Reframe lets you drag the picture in the viewer to move it and drag a corner
  to zoom in.
- Zoom lets you draw a box around the part of the picture that should fill the
  frame. The zoom covers part of the clip, and you drag its ends on the timeline
  to set when it starts and stops.

### Cutting

`X` cuts at the playhead. With nothing selected it cuts every lane. With a clip
selected under the playhead it cuts that clip and the clip linked to it, and
leaves other lanes whole.

`Delete` removes the selected clip and closes the gap. `Backspace` removes it
and leaves the gap.

### Moving clips

Drag a clip to move it along the timeline or onto another lane. Drag an edge to
trim it.

If you drop a clip into a gap that is too small, or onto a cut between two
clips, vedit moves everything after that point later by the amount needed. It
moves every lane, so picture and sound stay in sync. Media dropped from the
Media page behaves the same way. vedit refuses a drop onto the middle of a clip,
because fitting it would mean cutting that clip in two.

To close a gap, right-click the empty space and choose Close This Gap.
Everything after it moves earlier on every lane. If a clip on another lane sits
across the gap, vedit closes as much as that clip leaves room for.

Media dropped on a lane goes on that lane. If it has both picture and sound, the
other half goes on the matching lane, so a shot dropped on V2 puts its sound on
A2. If that lane is full, vedit uses the nearest lane with room and adds a lane
when none has any.

### Fades

Click a clip and a round handle appears at each top corner. Drag the left handle
inward for a fade in and the right handle inward for a fade out. The handle
stays at the end of the fade, so you can drag it again to change the length, or
back to the corner to remove the fade.

A video clip fades from and to black. An audio clip fades from and to silence.
The two are separate, so fading a shot does not fade its sound.

When a fade exists, a diamond appears in the middle of its line. Drag the
diamond up or down to bend the fade. There are five shapes, and the export uses
the shape you see. Right-click a clip and choose Fade to set a length or a shape
without dragging.

### Images

PNG, JPEG, WebP, BMP and TIFF files go on the timeline like clips. An image
arrives five seconds long, and you drag its end to hold it longer.

vedit draws an image over the lanes beneath it. The video shows around the image
and through the transparent parts of a PNG. An image with nothing beneath it
shows over black.

With the playhead on an image, drag it in the viewer to move it and drag a
corner to resize it. You do not need to select a tool first. Right-click the
clip and choose Image to fit it, fill the frame, pick a size, or put it in a
corner with a margin.

The fade handles on an image fade it in and out of view in a straight line.
Reframe, Zoom and Dissolve do not apply to images.

### Titles

`Ctrl+T` adds a title at the playhead on a lane of its own. A title draws over
the lanes beneath it. Drag it on the timeline to move or stretch it, and drag
the words in the viewer or in the title dialog to place them. Double-click a
title to edit it.

### Picture, speed and dissolves

Right-click a video clip for these commands.

- Picture has Fill Frame, zoom presets, rotate, flip and Add Move. Add Move
  makes the framing travel from a start to an end across the clip.
- Dissolve In adds a cross dissolve from the clip before it.
- Speed sets a preset from ¼× to 4×, or a multiplier you type. Pitch changes
  with speed in the preview and in the export.

The same menu has reverse, mute, link and unlink, enable and disable, and
delete. Audio clips add Normalise, Reset Gain and Clear Fades.

Right-click a track header to mute, lock or solo the lane, reset its gain, or
add, clear and delete lanes.

### Audio levels

On the Audio page, drag the line across a clip up or down to set its gain. Hold
`Shift` for fine steps. The line stops briefly at 0 dB. Double-click a fader to
set it to 0 dB. A fader drag is one undo step.

### Mouse

- Click the ruler or an empty part of a lane to move the playhead. This works
  during playback.
- `Ctrl` and the wheel zoom the timeline.
- The wheel scrolls the lanes. `Shift` and the wheel scroll along the timeline.
- Click a track header to mute the lane. `Shift`-click to lock it.

## Formats

### Import

vedit imports any file your ffmpeg can read and has no list of allowed formats.
That includes H.264, HEVC, VP8, VP9, AV1, ProRes, DNxHD, DNxHR, MJPEG and MPEG-2
video, and AAC, MP3, Opus, FLAC, AC3, E-AC3 and PCM audio, in MP4, MOV, MKV,
WebM, AVI and MXF files and in plain `.wav` and `.mp3` files.

You can cut clips of different sizes and frame rates together. vedit converts
each piece to the project's size and rate before joining them.

### Export

Export offers a fixed list of presets.

| Preset | Video | Audio |
|---|---|---|
| H.264 · MP4 | libx264 | AAC |
| H.264 · MP4 (NVENC) | h264_nvenc | AAC |
| HEVC · MP4 | libx265 | AAC |
| HEVC · MP4 (NVENC) | hevc_nvenc | AAC |
| ProRes 422 · MOV | prores_ks | PCM |
| DNxHR HQ · MOV | dnxhd | PCM |
| VP9 · WebM | libvpx-vp9 | Opus |

The NVENC presets appear only when your ffmpeg has the encoder. You choose the
quality separately, on a scale from draft to near-lossless. You also choose the
output size, which can match the timeline, use a named size, or be one you type.

## Keyboard

`View > Keyboard Layout` switches between vedit's keys and layouts for people
used to Premiere or Resolve. vedit remembers the choice, and tooltips and menus
show the keys of the layout you picked. The layouts differ in these keys.

| Action | vedit | Premiere | Resolve |
|---|---|---|---|
| Select tool | `V` | `V` | `A` |
| Cut tool | `C` | `C` | `B` |
| Cut at the playhead | `X` | `Ctrl+K` | `Ctrl+B`, `Ctrl+\` |
| Delete and close the gap | `Delete` | `Shift+Delete` | `Shift+Backspace`, `Delete` |
| Delete and leave the gap | `Backspace` | `Delete`, `Backspace` | `Backspace` |
| Zoom in, zoom out | `+`, `-` | `+`, `-` | `Ctrl++`, `Ctrl+-` |
| Zoom timeline to fit | `F` | `\` | `Shift+Z` |
| Snapping on or off | `S` | `S` | `N` |

All other keys are the same in the three layouts. Where Premiere or Resolve uses
a key for a feature vedit does not have, the key keeps its vedit meaning. In
Premiere `M` adds a marker, and in vedit it mutes a clip.

These are the keys of the vedit layout.

| Key | Action |
|---|---|
| `Space` | Play or pause |
| `J`, `K`, `L` | Shuttle back, pause, shuttle forward |
| `←`, `→` | Step one frame. Hold `Shift` to step one second. |
| `Home`, `End` | Go to the start or the end |
| `X` | Cut at the playhead |
| `Delete` | Delete and close the gap |
| `Backspace` | Delete and leave the gap |
| `M` | Mute or unmute the clip's audio |
| `R` | Play the clip backwards |
| `V`, `C` | Select tool, Cut tool |
| `T`, `Z` | Reframe tool, Zoom tool |
| `Esc` | Put the tool down, then deselect |
| `Ctrl+T` | Add a title at the playhead |
| `F` | Zoom the timeline to fit |
| `S` | Snapping on or off |
| `+`, `-` | Zoom in, zoom out |
| `Ctrl+Z`, `Ctrl+Shift+Z` | Undo, redo |
| `Ctrl+A` | Select all |
| `Ctrl+S`, `Ctrl+O` | Save, open a project |
| `Shift+1` to `Shift+4` | Media, Edit, Audio, Render page |
