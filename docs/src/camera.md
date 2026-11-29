# Camera

`clientSide.camera` captures Motion-JPEG frames from a program that writes
them to its standard output, and the web application serves them to browsers
as a `multipart/x-mixed-replace` stream at `/api/camera/stream.mjpg`. Driving
capture programs keeps the application independent of the Python version the
operating system's camera libraries are built for.

## Sources

| Source id | Camera | Capture program |
| --- | --- | --- |
| `rpicam:<n>` | Raspberry Pi camera *n* on the CSI connector | `rpicam-vid --codec mjpeg` (`libcamera-vid` on older systems) |
| `v4l2:/dev/videoN` | USB (UVC) camera | `ffmpeg`, copying the camera's own MJPEG stream; cameras without MJPEG are encoded instead |
| `test` | Moving test pattern | `ffmpeg` (`testsrc2`) |

`list_sources()` finds Raspberry Pi cameras with `rpicam-hello --list-cameras`
and USB cameras through `/sys/class/video4linux` (only the first node of each
USB camera, which carries the image). The initial source is set with
`MICROPLOTTER_CAMERA`: `auto` (the default) selects the first Raspberry Pi
camera, else the first USB camera; `none` disables the camera. The source can
be changed at run time in the camera dock or with `PUT /api/camera`.

## Behaviour

- One camera is shared by all clients; selecting a source changes it for every
  viewer.
- The capture process starts when the first viewer connects and stops five
  seconds after the last one disconnects.
- `GET /api/camera/snapshot.jpg` returns the latest frame, starting capture
  briefly if nobody is watching.
- Capture settings (resolution, frame rate, JPEG quality, extra `rpicam-vid`
  arguments) are listed in [Configuration](./configuration.md#camera).

## Troubleshooting

| Check | Command on the Pi |
| --- | --- |
| Raspberry Pi camera detected | `rpicam-hello --list-cameras` |
| Capture works outside the application | `rpicam-still -o test.jpg` |
| USB cameras and their formats | `v4l2-ctl --list-devices`, `ffmpeg -f v4l2 -list_formats all -i /dev/video0` |
| Errors from the capture program | `make logs` |

A Raspberry Pi camera that is not detected is usually a ribbon cable
inserted the wrong way round (on a Pi 4 the contacts face the HDMI ports) or a
third-party camera that needs its `dtoverlay` line in
`/boot/firmware/config.txt`.
