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


_DIGITS = {key: str(i) for i, key in enumerate(
    "ZERO ONE TWO THREE FOUR FIVE SIX SEVEN EIGHT NINE".split())}
_DIGITS.update({f"NUMPAD_{i}": str(i) for i in range(10)})


def number_header(text, label, problem="", unit=""):
    hint = f"{problem}   Esc: cancel" if problem else CONFIRM_HINT
    return f"[{text}{unit}]   {label}   Backspace: edit   {hint}"


def incomplete(text):
    return text in {'-', '.', '-.'}


def edit_number(text, event):
    """Return the edited decimal string, or None for unrelated events."""
    if (event.type == 'MOUSEMOVE' or not pressed(event) or getattr(event, 'ctrl', False)
            or getattr(event, 'alt', False) or getattr(event, 'oskey', False)):
        return None
    key = event.type
    if key == 'BACK_SPACE':
        return text[:-1] if text else None
    if key in {'MINUS', 'NUMPAD_MINUS'}:
        return text[1:] if text.startswith('-') else '-' + text
    if key in {'PERIOD', 'NUMPAD_PERIOD', 'COMMA'}:
        return text if '.' in text else text + '.'
    if key in _DIGITS:
        return text + _DIGITS[key] if len(text) < 16 else text
    return None
