"""Fit WeChat PDF text to the browser's print sizes without reflowing the page."""

from collections import defaultdict
from dataclasses import dataclass
from io import BytesIO


@dataclass
class _TextRun:
    start: int
    end: int
    transform: tuple
    clip: tuple
    chars: list


def _pdf_item_header(page, column_count):
    bands = defaultdict(list)
    for rect in page.rects:
        color = rect["non_stroking_color"]
        if rect["fill"] and isinstance(color, tuple) and tuple(round(c * 255) for c in color) == (245, 241, 233):
            bands[rect["top"], rect["bottom"]].append(rect)
    for cells in bands.values():
        if len(cells) == column_count:
            cells.sort(key=lambda cell: cell["x0"])
            if all(abs(left["x1"] - right["x0"]) <= 0.1 for left, right in zip(cells, cells[1:])):
                return cells
    return []


def _text_runs(operations, page):
    """Read the axis-aligned, one-glyph text operations emitted by wkhtmltopdf."""
    transform = (1, 1, 0, 0)
    clip = (0, 0, page.width, page.height)
    stack = []
    path = []
    curved_path = False
    runs = []
    offset = 0
    start = first_char = 0
    for index, (args, operator) in enumerate(operations):
        if operator == b"q":
            stack.append((transform, clip))
        elif operator == b"Q":
            if not stack:
                return []
            transform, clip = stack.pop()
        elif operator == b"cm":
            a, b, c, d, e, f = map(float, args)
            if b or c or not a or not d:
                return []
            x_scale, y_scale, left, bottom = transform
            transform = (a * x_scale, d * y_scale, e * x_scale + left, f * y_scale + bottom)
        elif operator in (b"m", b"l", b"re"):
            x_scale, y_scale, left, bottom = transform
            x, y = map(float, args[:2])
            path.append((x * x_scale + left, y * y_scale + bottom))
            if operator == b"re":
                width, height = map(float, args[2:])
                path.append(((x + width) * x_scale + left, (y + height) * y_scale + bottom))
        elif operator in (b"c", b"v", b"y"):
            curved_path = True
        elif operator in (b"W", b"W*") and (path or curved_path):
            if curved_path:
                return []
            xs, ys = zip(*path)
            if len(path) not in (2, 4, 5) or len(set(xs)) != 2 or len(set(ys)) != 2:
                return []
            clip = (max(clip[0], min(xs)), max(clip[1], min(ys)), min(clip[2], max(xs)), min(clip[3], max(ys)))
        elif operator in (b"n", b"f", b"F", b"f*", b"S", b"s", b"B", b"B*", b"b", b"b*"):
            path.clear()
            curved_path = False
        elif operator == b"BT":
            start, first_char = index, offset
        elif operator == b"Tj":
            offset += 1
        elif operator in (b"TJ", b"'", b'"'):
            return []
        elif operator == b"ET" and offset > first_char:
            runs.append(_TextRun(start, index, transform, clip, page.chars[first_char:offset]))
    return runs if offset == len(page.chars) else []


def _text_lines(runs):
    lines = []
    for run in runs:
        if not any(char["text"].strip() for char in run.chars):
            continue
        left = min(char["x0"] for char in run.chars)
        bottom = min(char["y0"] for char in run.chars)
        right = max(char["x1"] for char in run.chars)
        top = max(char["y1"] for char in run.chars)
        baseline = run.chars[0]["matrix"][5]
        if lines:
            previous_runs, (x0, y0, x1, y1), previous_baseline = lines[-1]
            if run.clip == previous_runs[-1].clip and abs(baseline - previous_baseline) < .55 and -.8 <= left - x1 <= 4:
                previous_runs.append(run)
                lines[-1] = (previous_runs, (min(left, x0), min(bottom, y0), max(right, x1), max(top, y1)), baseline)
                continue
        lines.append(([run], (left, bottom, right, top), baseline))
    return lines


def _line_scale(line, lines, page, body_size, title_size):
    runs, (left, bottom, right, top), _ = line
    clip_left, clip_bottom, clip_right, clip_top = runs[0].clip
    room_left = max(clip_left, min(22.5, left))
    room_right = min(clip_right, max(page.width - 22.5, right))
    room_bottom = max(clip_bottom, min(28.3, bottom)) if bottom >= 29 else clip_bottom
    room_top = min(clip_top, max(page.height - 22.5, top))

    centered_title = page.height - bottom < 65 and abs((left + right) / 2 - page.width / 2) < 20
    current_size = max(char["size"] for run in runs for char in run.chars)
    if current_size <= 0 or right <= left or top <= bottom:
        return 1, left, bottom
    if centered_title and current_size >= 9.4:
        x, target = (left + right) / 2, title_size
    else:
        x = right if room_right - right < min(14, left - room_left) else left
        target = 9 if top < 29 else body_size
    y = (bottom + top) / 2

    # Divide the free space between neighbouring lines so both can grow.
    for other in lines:
        if other is line:
            continue
        _, (x0, y0, x1, y1), _ = other
        if y0 < top + 2 and y1 > bottom - 2:
            if x1 <= left:
                room_left = max(room_left, (x1 + left) / 2 + .25)
            if x0 >= right:
                room_right = min(room_right, (x0 + right) / 2 - .25)
        if x0 < right + 2 and x1 > left - 2:
            if y1 <= bottom:
                room_bottom = max(room_bottom, (y1 + bottom) / 2 + .25)
            if y0 >= top:
                room_top = min(room_top, (y0 + top) / 2 - .25)

    available = (
        (x - room_left, x - left),
        (room_right - x, right - x),
        (y - room_bottom, y - bottom),
        (room_top - y, top - y),
    )
    factor = min(target / current_size, *(room / used for room, used in available if used > .001))
    return factor, x, y


def _intersects(a, b):
    return min(a[2], b[2]) - max(a[0], b[0]) > .15 and min(a[3], b[3]) - max(a[1], b[1]) > .15


def _resize_page(operations, page, body_size, title_size):
    from pypdf.generic import FloatObject

    lines = _text_lines(_text_runs(operations, page))
    boxes = [line[1] for line in lines]
    insertions = defaultdict(list)
    for index, line in enumerate(lines):
        factor, x, y = _line_scale(line, lines, page, body_size, title_size)
        if factor < 1.015:
            continue
        original = line[1]
        def scaled_box(scale):
            return tuple(anchor + (edge - anchor) * scale for edge, anchor in zip(original, (x, y, x, y)))

        box = scaled_box(factor)
        blocked = [
            bounds for other, bounds in enumerate(boxes)
            if other != index and _intersects(box, bounds) and not _intersects(original, lines[other][1])
        ]
        if blocked:
            low, high = 1, factor
            for _ in range(6):
                trial = (low + high) / 2
                if any(_intersects(scaled_box(trial), bounds) for bounds in blocked):
                    high = trial
                else:
                    low = trial
            factor, box = low, scaled_box(low)
            if factor < 1.015:
                continue
        boxes[index] = box
        for run in line[0]:
            sx, sy, tx, ty = run.transform
            dx = (1 - factor) * (x - tx) / sx
            dy = (1 - factor) * (y - ty) / sy
            matrix = [FloatObject(n) for n in (factor, 0, 0, factor, dx, dy)]
            insertions[run.start].extend((([], b"q"), (matrix, b"cm")))
            insertions[run.end + 1].append(([], b"Q"))
    if not insertions:
        return operations
    output = []
    for index, operation in enumerate(operations):
        output.extend(insertions.get(index, ()))
        output.append(operation)
    output.extend(insertions.get(len(operations), ()))
    return output


def fit_text_to_print_layout(content, doctype):
    """Change text scale in-place on the existing pages, retaining every original line."""
    import pdfplumber
    from pypdf import PdfWriter

    with pdfplumber.open(BytesIO(content)) as source:
        if doctype == "Pick List":
            body_size, title_size = 12, 15
        elif doctype == "Delivery Note":
            body_size = next((size for count, size in ((8, 10.5), (9, 9), (10, 8))
                              if _pdf_item_header(source.pages[0], count)), None)
            if not body_size:
                return content
            title_size = body_size * 1.25
        else:
            body_size, title_size = 9, 18
        writer = PdfWriter(clone_from=BytesIO(content))
        changed = False
        for page, target in zip(source.pages, writer.pages):
            stream = target.get_contents()
            if stream is None or not page.chars:
                continue
            original = stream.operations
            operations = _resize_page(original, page, body_size, title_size)
            if operations is not original:
                stream.operations = operations
                target.replace_contents(stream)
                changed = True
        if not changed:
            return content
        out = BytesIO()
        writer.write(out)
        out.seek(0)
        with pdfplumber.open(out) as rendered:
            # The supported stream shape preserves every glyph. Keep the input if extraction disagrees.
            if any(
                [char["text"] for char in old.chars] != [char["text"] for char in new.chars]
                for old, new in zip(source.pages, rendered.pages)
            ):
                return content
        return out.getvalue()
