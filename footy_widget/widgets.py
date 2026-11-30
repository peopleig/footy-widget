"""Persistent, toolkit-independent desktop layouts in logical work-area units."""
import math

SIZES = {"comfortable": (304, 208)}
CORNERS = {"bottom-left", "bottom-right", "top-left", "top-right"}


def instance(value, index=0):
    """Migrate the phase-2 {id, team} shape without changing its identity."""
    result = {"id": value["id"], "team": value["team"], "size": "comfortable",
              "text_color": None, "background_image": None, "image_fit": "auto", "image_width": 0, "image_height": 0, "color": "#000000", "border_color": "#ffffff", "number": index + 1, "monitor": "primary", "x": 0.02 + (index // 3) * .2, "y": 0.04 + (index % 3) * .26}
    result.update(value)
    if result["size"] == "compact":result["size"] = "comfortable"
    if result.get('background_image'):
        from pathlib import Path
        if not Path(result['background_image']).is_file():
            result.update(background_image=None,image_width=0,image_height=0)
    result["color"] = LEGACY_COLORS.get(result["color"], result["color"])
    return validate(result)


def validate(value):
    if (not isinstance(value, dict) or set(value) != {"id", "team", "size", "monitor", "x", "y", "color", "border_color", "number", "background_image", "image_fit", "image_width", "image_height", "text_color"}
            or not all(isinstance(value.get(k), str) and 0 < len(value[k]) <= 160 for k in ("id", "team", "monitor"))
            or type(value.get("number")) is not int or value["number"] < 1 or value.get("size") not in SIZES):
        raise ValueError("Invalid widget identity, size, or monitor")
    if value.get('image_fit') not in ('auto','stretch','cover') or any(type(value.get(k)) is not int or not 0<=value[k]<=2048 for k in ('image_width','image_height')):
        raise ValueError('Invalid image fit or dimensions')
    if value.get('background_image') is not None:
        from pathlib import Path
        from .media import background_dir
        path=Path(value['background_image']) if isinstance(value['background_image'],str) else None
        if not path or path.suffix!='.png' or path.parent.resolve()!=background_dir().resolve() or not path.is_file():raise ValueError('Choose an imported card background')
    hex_color(value["color"])
    hex_color(value["border_color"])
    if value["text_color"] is not None:hex_color(value["text_color"])
    for key in ("x", "y"):
        if type(value[key]) not in (int, float) or not math.isfinite(value[key]) or not 0 <= value[key] <= 1:
            raise ValueError("Widget coordinates must be finite fractions between 0 and 1")
    return dict(value)


def place(value, work):
    """Fractions describe available travel: endpoints remain visible at every scale."""
    inset_x, inset_y = min(MARGIN, work["width"] / 4), min(MARGIN, work["height"] / 4)
    width, height = SIZES[value["size"]]
    width, height = min(width, work["width"]-2*inset_x), min(height, work["height"]-2*inset_y)
    return {"x": work["x"] + inset_x + round(value["x"] * max(0, work["width"] - 2*inset_x - width)),
            "y": work["y"] + inset_y + round(value["y"] * max(0, work["height"] - 2*inset_y - height)),
            "width": width, "height": height}


def relative(x, y, size, work, neighbours=(), threshold=12):
    width, height = SIZES[size]
    max_x, max_y = max(0, work["width"] - width), max(0, work["height"] - height)
    x, y = max(0, min(max_x, x - work["x"])), max(0, min(max_y, y - work["y"]))
    guides = []
    xs, ys = [0, max_x], [0, max_y]
    for other in neighbours:
        xs.extend([other["x"] - work["x"], other["x"] - work["x"] + other["width"] + 12])
        ys.extend([other["y"] - work["y"], other["y"] - work["y"] + other["height"] + 12])
    for axis, candidates, value in (("x", xs, x), ("y", ys, y)):
        closest = min(candidates, key=lambda target: abs(value - target))
        if abs(value - closest) <= threshold:
            if axis == "x":
                x = max(0, min(max_x, closest))
            else:
                y = max(0, min(max_y, closest))
            guides.append(axis)
    return {"x": x / max_x if max_x else 0, "y": y / max_y if max_y else 0, "guides": guides}


def popup_position(work, width, height, corner="bottom-left"):
    width, height = min(width, work["width"]), min(height, work["height"])
    inset_x, inset_y = min(24, (work["width"] - width) / 2), min(24, (work["height"] - height) / 2)
    return (work["x"] + (inset_x if corner.endswith("left") else work["width"] - width - inset_x),
            work["y"] + (inset_y if corner.startswith("top") else work["height"] - height - inset_y))

MARGIN = 24
GAP = 8
LEGACY_COLORS = {'cream':'#000000', 'green':'#dcebd8', 'blue':'#dceafb', 'rose':'#f5dedb', 'lavender':'#e9e1f5'}


def hex_color(value):
    import re
    if not isinstance(value, str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', value):
        raise ValueError('Enter a color as #RRGGBB')
    return value.lower()


def monitor_for(item, monitors):
    return next((m for m in monitors if m['id'] == item['monitor']),
                next((m for m in monitors if m.get('primary')), monitors[0] if monitors else
                     {'id':'primary','x':0,'y':0,'width':1920,'height':1080,'primary':True}))


def overlaps(a, b):
    return (a['x'] < b['x'] + b['width'] + GAP and b['x'] < a['x'] + a['width'] + GAP
            and a['y'] < b['y'] + b['height'] + GAP and b['y'] < a['y'] + a['height'] + GAP)


def available(item, widgets, monitors):
    work = monitor_for(item, monitors)
    rect = place(item, work)
    return all(other['id'] == item['id'] or monitor_for(other, monitors)['id'] != work['id']
               or not overlaps(rect, place(other, work)) for other in widgets)


def vacant(item, widgets, monitors):
    candidates = [{**item,'x':x/4,'y':y/3} for y in range(4) for x in range(5)]
    candidates.sort(key=lambda c:(c['x']-item['x'])**2+(c['y']-item['y'])**2)
    return next((c for c in candidates if available(c, widgets, monitors)), None)


def repair_layout(widgets, monitors):
    result = []
    for item in widgets:
        result.append(item if available(item, result, monitors) else vacant(item, result, monitors) or item)
    return result
