"""Shared conventions for Blender modal transforms."""
from mathutils import Vector

CANCEL = {'ESC', 'RIGHTMOUSE', 'WINDOW_DEACTIVATE'}
CONFIRM = {'LEFTMOUSE', 'RET', 'NUMPAD_ENTER'}
CONTROLS = {'LEFT_CTRL', 'RIGHT_CTRL'}
SNAP_PIXELS = 14
SLIDE_PIXELS = 200
FINE_GAIN = .1
CONFIRM_HINT = "LMB/Enter: confirm   Esc/RMB: cancel"
HINT = "Shift: fine   " + CONFIRM_HINT


def drag_header(label, *, error="", controls="", limited=False):
    """Only offer confirmation for an actionable preview."""
    if error:
        return f"{error}   Adjust movement   Esc/RMB: cancel"
    if limited:
        label += "  (limit)"
    return f"{label}   {controls}{HINT}"


def pressed(event):
    return event.value == 'PRESS' and not getattr(event, 'is_repeat', False)


def snap_held(event):
    return event.value == 'PRESS' if event.type in CONTROLS else getattr(event, 'ctrl', False)


def gain(event):
    return FINE_GAIN if event.shift else 1.0


def track_mouse(drag, event):
    mouse = Vector((event.mouse_x, event.mouse_y))
    drag.delta += (mouse - drag.last_mouse) * gain(event)
    drag.last_mouse = mouse
