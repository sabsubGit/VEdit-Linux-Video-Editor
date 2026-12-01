# vedit

A small video editor for Linux. You import files, cut them, and export the
result.

vedit reads any file your ffmpeg can read. It exists because DaVinci Resolve's
free Linux build cannot open H.264 video with AAC audio in an MP4, which is what
most cameras, phones and screen recorders produce.

## Install

You need Python 3.11 or newer, and `ffmpeg` and `ffprobe` on your `PATH`.

```bash
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/python -m vedit
```

To add vedit to your application launcher and open `.vedit` files with it, run
this once. It writes to `~/.local/share` and needs no root.

```bash
.venv/bin/python -m vedit --install-desktop
```

## What it does

- Browse folders as thumbnails. A clip is processed only when you use it.
- Cut, trim and move clips on three video lanes and three audio lanes.
- Drop a clip where it does not fit and the clips after it move to make room.
- Fade video and audio in and out, with a choice of fade shapes.
- Lay images over the picture, with transparency, and resize them in the viewer.
- Add titles and cross dissolves.
- Reframe, zoom, rotate and flip a shot, and change its speed or reverse it.
- Set clip and lane levels on a mixer with meters.
- Autosave every 15 seconds, and recover the work after a crash.
- Keep clips on the timeline when their files go missing, and relink them.

Right-click a clip, a gap or a track header for the commands that apply to it.

## Formats

vedit imports any video, audio or image file your ffmpeg can read, and cuts
clips of different sizes and frame rates together. The first clip on an empty
timeline sets the project's size and frame rate.

Export uses a fixed list of presets.

| Preset | Video | Audio |
|---|---|---|
| H.264 · MP4 | libx264 | AAC |
| H.264 · MP4 (NVENC) | h264_nvenc | AAC |
| HEVC · MP4 | libx265 | AAC |
| HEVC · MP4 (NVENC) | hevc_nvenc | AAC |
| ProRes 422 · MOV | prores_ks | PCM |
| DNxHR HQ · MOV | dnxhd | PCM |
| VP9 · WebM | libvpx-vp9 | Opus |

The NVENC presets appear only when your ffmpeg has the encoder.

## Keyboard

| Key | Action |
|---|---|
| `Space` | Play or pause |
| `J`, `K`, `L` | Shuttle back, pause, shuttle forward |
| `←`, `→` | Step one frame. Hold `Shift` to step one second. |
| `X` | Cut at the playhead |
| `Delete` | Delete and close the gap |
| `Backspace` | Delete and leave the gap |
| `V`, `C`, `T`, `Z` | Select, Cut, Reframe and Zoom tools |
| `Ctrl+T` | Add a title |
| `M`, `R` | Mute the clip, play it backwards |
| `S` | Snapping on or off |
| `F`, `+`, `-` | Zoom the timeline to fit, in, out |
| `Ctrl+Z`, `Ctrl+Shift+Z` | Undo, redo |
| `Ctrl+S` | Save |
| `Shift+1` to `Shift+4` | Media, Edit, Audio, Render page |

`View > Keyboard Layout` switches to the Premiere or Resolve keys for the tools,
cutting, deleting and zooming.
