"""Camera and lens controls for previz-style framing."""

from ..ui.camera import FRAME_ASPECTS as ASPECTS
from .base import NumberReq, OptionReq, PointReq, command


@command("camera", aliases=("cam",), mutates=False)
def cmd_camera(ctx):
    """Set the view's lens, sensor, camera position or frame guides."""
    vp = ctx.viewport
    cam = vp.camera
    action = yield OptionReq(
        f"Camera ({cam.focal_length:.0f}mm on {cam.sensor_name})",
        options=["Lens", "Sensor", "Place", "Frame"], default="Lens")

    if action == "Lens":
        mm = yield NumberReq("Focal length (mm)",
                             default=round(cam.focal_length, 1),
                             minimum=1.0)
        vp.set_lens(mm)
        ctx.echo(f"Lens: {mm:g}mm on {cam.sensor_name} "
                 f"(vertical fov {cam.fov:.1f}°).")

    elif action == "Sensor":
        from ..ui.camera import SENSORS
        keep_focal = cam.focal_length
        choice = yield OptionReq("Sensor / film back",
                                 options=list(SENSORS),
                                 default=cam.sensor_name)
        vp.set_sensor(choice)                 # same glass, new sensor
        w, h = cam.sensor
        ctx.echo(f"Sensor: {choice} ({w:g}x{h:g}mm), "
                 f"still {keep_focal:.0f}mm.")

    elif action == "Place":
        eye = yield PointReq("Camera position")
        target = yield PointReq("Camera target", rubber_from=eye)
        if not vp.place_camera(eye, target):
            ctx.echo("Camera and target coincide.")
            return
        ctx.echo(f"Camera placed at {tuple(round(c, 2) for c in eye)} "
                 f"looking at {tuple(round(c, 2) for c in target)} "
                 f"({cam.focal_length:.0f}mm).")

    elif action == "Frame":
        choice = yield OptionReq("Frame guide aspect",
                                 options=list(ASPECTS), default="2.39")
        vp.set_frame_aspect(ASPECTS[choice])
        if vp.frame_aspect:
            ctx.echo(f"Frame guides on: {choice} "
                     "(area outside the frame is dimmed).")
        else:
            ctx.echo("Frame guides off.")
