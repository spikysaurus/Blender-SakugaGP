bl_info = {
    "name": "MorePaint - Lasso Tool",
    "author": "Sadewoo (Spikysaurus)",
    "version": (0, 0, 1),
    "blender": (5, 3, 0),
    "location": "Image Editor > Paint Toolbar",
    "description": "Select, transform, cut (ctrl-x), copy (ctrl+c), paste (ctrl+v), and delete (x) the selected pixels",
    "doc_url": "https://spikysaurus.github.io/",
    "category": "Image",
}

import bpy
import gpu
import math
import copy
from array import array
from gpu_extras.batch import batch_for_shader

try:
    import numpy as np
except ImportError:
    np = None

SHOW_DASHED_OUTLINE = True
MIN_SELECTION_PIXELS = 1
HIT_RADIUS = 12
ROTATE_HANDLE_OFFSET = 24
HISTORY_LIMIT = 50

_selection = {
    "image": None, "pixels": set(), "outline": [],
    "drawing": None, "transform_bounds": None,
}
_clipboard = None
_undo_history = []
_redo_history = []
_addon_keymaps = []
_draw_handle = None


def read_pixels(image):
    data = array('f', [0.0]) * (image.size[0] * image.size[1] * 4)
    image.pixels.foreach_get(data)
    return data


def pixel_bounds(pixels, width):
    if not pixels:
        return None
    xs = [i % width for i in pixels]
    ys = [i // width for i in pixels]
    return min(xs), max(xs) + 1, min(ys), max(ys) + 1


def image_xy(region, x, y, image):
    vx, vy = region.view2d.region_to_view(x, y)
    return vx * image.size[0], vy * image.size[1]


def screen_xy(region, image, x, y):
    w, h = image.size[:]
    return region.view2d.view_to_region(x / w, y / h, clip=False)


def point_in_polygon(x, y, points):
    inside, j = False, len(points) - 1
    for i, (xi, yi) in enumerate(points):
        xj, yj = points[j]
        if (yi > y) != (yj > y):
            cross = (xj - xi) * (y - yi) / (yj - yi) + xi
            if x < cross:
                inside = not inside
        j = i
    return inside


def rasterize(points, width, height):
    if len(points) < 3:
        return set()

    x0 = max(0, math.floor(min(p[0] for p in points)))
    x1 = min(width, math.ceil(max(p[0] for p in points)))
    y0 = max(0, math.floor(min(p[1] for p in points)))
    y1 = min(height, math.ceil(max(p[1] for p in points)))
    if x0 >= x1 or y0 >= y1:
        return set()

    if np is not None:
        xs = np.arange(x0, x1, dtype=np.float64) + 0.5
        result = set()
        for y in range(y0, y1):
            py = y + 0.5
            inside = np.zeros(xs.shape, dtype=np.bool_)
            j = len(points) - 1
            for i, (xi, yi) in enumerate(points):
                xj, yj = points[j]
                if (yi > py) != (yj > py):
                    cross = (xj - xi) * (py - yi) / (yj - yi) + xi
                    inside ^= xs < cross
                j = i
            row_xs = np.flatnonzero(inside) + x0
            result.update((row_xs + y * width).tolist())
        return result

    return {
        y * width + x
        for y in range(y0, y1)
        for x in range(x0, x1)
        if point_in_polygon(x + 0.5, y + 0.5, points)
    }


def polygon_area(points):
    if len(points) < 3:
        return 0
    return abs(sum(
        points[i][0] * points[(i + 1) % len(points)][1]
        - points[(i + 1) % len(points)][0] * points[i][1]
        for i in range(len(points))
    )) * 0.5


def capture(image):
    return {
        "image": image, "data": read_pixels(image),
        "pixels": set(_selection["pixels"]),
        "outline": list(_selection["outline"]),
        "drawing": copy.deepcopy(_selection["drawing"]),
        "bounds": _selection["transform_bounds"],
        "clipboard": copy.deepcopy(_clipboard),
    }


def restore(state, context):
    global _clipboard
    image = state["image"]
    image.pixels.foreach_set(state["data"])
    image.update()
    _selection.update(
        image=image, pixels=set(state["pixels"]),
        outline=list(state["outline"]),
        drawing=copy.deepcopy(state["drawing"]),
        transform_bounds=state["bounds"],
    )
    _clipboard = copy.deepcopy(state["clipboard"])
    if context.area:
        context.area.tag_redraw()


def record(before, image):
    after = capture(image)
    if (
        before["data"] != after["data"]
        or before["pixels"] != after["pixels"]
        or before["outline"] != after["outline"]
        or before["clipboard"] != after["clipboard"]
    ):
        _undo_history.append((before, after))
        if len(_undo_history) > HISTORY_LIMIT:
            del _undo_history[0]
        _redo_history.clear()


def reset_selection(context):
    _selection.update(
        pixels=set(), outline=[], drawing=None, transform_bounds=None
    )
    if context.area:
        context.area.tag_redraw()


def selection_poll(context):
    return bool(
        context.area and context.area.type == 'IMAGE_EDITOR'
        and context.space_data.image
        and _selection["image"] == context.space_data.image
        and _selection["pixels"]
    )


def alpha_over(dst, src):
    sa, da = src[3], dst[3]
    out_a = sa + da * (1.0 - sa)
    if out_a <= 0:
        return (0.0, 0.0, 0.0, 0.0)
    factor = da * (1.0 - sa)
    return (
        (src[0] * sa + dst[0] * factor) / out_a,
        (src[1] * sa + dst[1] * factor) / out_a,
        (src[2] * sa + dst[2] * factor) / out_a,
        out_a,
    )


def get_handles(region, image, bounds):
    x0, x1, y0, y1 = bounds
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    specs = [
        ((x0, y0), (x1, y1), 'SCALE'),
        ((x1, y0), (x0, y1), 'SCALE'),
        ((x1, y1), (x0, y0), 'SCALE'),
        ((x0, y1), (x1, y0), 'SCALE'),
        ((cx, cy), (cx, cy), 'MOVE'),
    ]
    result = [
        (screen_xy(region, image, *p), p, a, mode)
        for p, a, mode in specs
    ]
    top = screen_xy(region, image, cx, y1)
    result.append(((top[0], top[1] + ROTATE_HANDLE_OFFSET),
                   (cx, cy), (cx, cy), 'ROTATE'))
    return result


def draw_lines(coords, color, width):
    if not coords:
        return
    shader = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
    batch = batch_for_shader(shader, 'LINES', {"pos": coords})
    vp = gpu.state.viewport_get()
    shader.bind()
    shader.uniform_float("viewportSize", (vp[2], vp[3]))
    shader.uniform_float("lineWidth", width)
    shader.uniform_float("color", color)
    batch.draw(shader)


def draw_points(coords, color, size):
    if not coords:
        return
    shader = gpu.shader.from_builtin('POINT_UNIFORM_COLOR')
    batch = batch_for_shader(shader, 'POINTS', {"pos": coords})
    gpu.state.point_size_set(size)
    shader.bind()
    shader.uniform_float("color", color)
    batch.draw(shader)
    gpu.state.point_size_set(1)


def dashed_segments(points, region, image):
    if len(points) < 2:
        return []
    screen = [screen_xy(region, image, *p) for p in points]
    coords, phase = [], 0.0
    dash, gap = 7.0, 5.0
    for i, (ax, ay) in enumerate(screen):
        bx, by = screen[(i + 1) % len(screen)]
        dx, dy = bx - ax, by - ay
        length = math.hypot(dx, dy)
        pos = 0.0
        while pos < length:
            cycle = phase % (dash + gap)
            step = min(length-pos, dash-cycle if cycle < dash else dash+gap-cycle)
            if cycle < dash and step > 0:
                t0, t1 = pos/length, (pos+step)/length
                coords.extend(((ax+dx*t0, ay+dy*t0),
                               (ax+dx*t1, ay+dy*t1)))
            pos += step
            phase += step
    return coords


def draw_overlay():
    context = bpy.context
    area, region = context.area, context.region
    if not area or area.type != 'IMAGE_EDITOR' or not region:
        return
    image = area.spaces.active.image
    if not image or image != _selection["image"]:
        return

    outline = _selection["drawing"] or _selection["outline"]
    if SHOW_DASHED_OUTLINE and len(outline) >= 2:
        gpu.state.blend_set('ALPHA')
        coords = dashed_segments(outline, region, image)
        draw_lines(coords, (0, 0, 0, 0.95), 3)
        draw_lines(coords, (1, 1, 1, 1), 1.4)

    if _selection["drawing"] is not None:
        gpu.state.blend_set('NONE')
        return

    bounds = _selection["transform_bounds"] or pixel_bounds(
        _selection["pixels"], image.size[0]
    )
    if not bounds:
        gpu.state.blend_set('NONE')
        return

    x0, x1, y0, y1 = bounds
    corners = [
        screen_xy(region, image, x0, y0),
        screen_xy(region, image, x1, y0),
        screen_xy(region, image, x1, y1),
        screen_xy(region, image, x0, y1),
    ]
    edges = []
    for i in range(4):
        edges.extend((corners[i], corners[(i + 1) % 4]))

    handles = get_handles(region, image, bounds)
    top = screen_xy(region, image, (x0+x1)/2, y1)
    gpu.state.blend_set('ALPHA')
    draw_lines(edges, (0, 0, 0, 1), 4)
    draw_lines(edges, (0.2, 0.7, 1, 1), 2)
    draw_lines([top, handles[-1][0]], (0.2, 0.7, 1, 1), 2)
    pts = [h[0] for h in handles]
    draw_points(pts, (0, 0, 0, 1), 9)
    draw_points(pts, (1, 1, 1, 1), 5)
    draw_points([pts[-1]], (1, 0.4, 0.2, 1), 8)
    gpu.state.blend_set('NONE')


class IMAGE_OT_pixel_lasso(bpy.types.Operator):
    bl_idname = "image.pixel_lasso"
    bl_label = "Pixel Lasso"
    bl_options = {'BLOCKING'}

    @classmethod
    def poll(cls, context):
        return bool(context.area and context.area.type == 'IMAGE_EDITOR'
                    and context.space_data.image)

    def invoke(self, context, event):
        self.image = context.space_data.image
        self.region = context.region
        self.w, self.h = self.image.size[:]
        self.transforming = False
        mx, my = event.mouse_region_x, event.mouse_region_y

        if _selection["image"] == self.image and _selection["pixels"]:
            bounds = pixel_bounds(_selection["pixels"], self.w)
            hit = min(get_handles(self.region, self.image, bounds),
                      key=lambda h: (h[0][0]-mx)**2+(h[0][1]-my)**2)
            if (hit[0][0]-mx)**2+(hit[0][1]-my)**2 <= HIT_RADIUS**2:
                self.transforming = True
                self.before = capture(self.image)
                self.mode, self.handle, self.anchor = hit[3], hit[1], hit[2]
                self.start_pixels = set(_selection["pixels"])
                self.start_outline = list(_selection["outline"])
                self.start_bounds = bounds
                self.start_view = self.region.view2d.region_to_view(mx, my)
                self.center_screen = screen_xy(
                    self.region, self.image, *self.anchor
                )
                self.start_angle = math.atan2(
                    my-self.center_screen[1], mx-self.center_screen[0]
                )
                self.transform = (0, 0, 1, 1, 0)
                _selection["transform_bounds"] = bounds
                context.window_manager.modal_handler_add(self)
                return {'RUNNING_MODAL'}

        self.last = (mx, my)
        self.points = [image_xy(self.region, mx, my, self.image)]
        _selection.update(image=self.image, drawing=self.points,
                          transform_bounds=None)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def update_transform(self, mx, my):
        vx, vy = self.region.view2d.region_to_view(mx, my)
        ax, ay = self.anchor
        dx = dy = 0
        sx = sy = 1.0
        angle = 0.0
        if self.mode == 'MOVE':
            dx = round((vx-self.start_view[0]) * self.w)
            dy = round((vy-self.start_view[1]) * self.h)
        elif self.mode == 'SCALE':
            px, py = vx*self.w, vy*self.h
            hx, hy = self.handle
            sx = (px-ax)/(hx-ax) if hx != ax else 1.0
            sy = (py-ay)/(hy-ay) if hy != ay else 1.0
        else:
            angle = math.atan2(my-self.center_screen[1],
                               mx-self.center_screen[0])-self.start_angle
        self.transform = dx, dy, sx, sy, angle

        def move_point(x, y):
            if self.mode == 'MOVE':
                return x+dx, y+dy
            if self.mode == 'SCALE':
                return ax+(x-ax)*sx, ay+(y-ay)*sy
            c, s = math.cos(angle), math.sin(angle)
            return ax+(x-ax)*c-(y-ay)*s, ay+(x-ax)*s+(y-ay)*c

        _selection["outline"] = [
            move_point(x, y) for x, y in self.start_outline
        ]
        x0, x1, y0, y1 = self.start_bounds
        pts = [move_point(x, y) for x, y in
               [(x0,y0), (x1,y0), (x1,y1), (x0,y1)]]
        _selection["transform_bounds"] = (
            min(p[0] for p in pts), max(p[0] for p in pts),
            min(p[1] for p in pts), max(p[1] for p in pts),
        )

    def apply_transform(self):
        dx, dy, sx, sy, angle = self.transform
        ax, ay = self.anchor
        w, h = self.w, self.h
        source_data = read_pixels(self.image)
        output = array('f', source_data)
        zero = array('f', (0, 0, 0, 0))
        for i in self.start_pixels:
            output[i*4:i*4+4] = zero

        x0, x1, y0, y1 = self.start_bounds
        corners = [(x0,y0), (x1,y0), (x1,y1), (x0,y1)]

        def forward(x, y):
            if self.mode == 'MOVE':
                return x+dx, y+dy
            if self.mode == 'SCALE':
                return ax+(x-ax)*sx, ay+(y-ay)*sy
            c, s = math.cos(angle), math.sin(angle)
            return ax+(x-ax)*c-(y-ay)*s, ay+(x-ax)*s+(y-ay)*c

        tc = [forward(x, y) for x, y in corners]
        bx0 = max(0, math.floor(min(p[0] for p in tc))-1)
        bx1 = min(w, math.ceil(max(p[0] for p in tc))+1)
        by0 = max(0, math.floor(min(p[1] for p in tc))-1)
        by1 = min(h, math.ceil(max(p[1] for p in tc))+1)
        pasted = set()

        if np is not None and bx0 < bx1 and by0 < by1:
            src = np.frombuffer(source_data, dtype=np.float32).reshape((-1, 4))
            out = np.frombuffer(output, dtype=np.float32).reshape((-1, 4))
            selected = np.zeros(w*h, dtype=np.bool_)
            si_all = np.fromiter(self.start_pixels, dtype=np.int64)
            selected[si_all] = True
            yy, xx = np.mgrid[by0:by1, bx0:bx1]
            px, py = xx+0.5, yy+0.5

            if self.mode == 'MOVE':
                qx, qy = px-dx, py-dy
            elif self.mode == 'SCALE':
                if sx == 0 or sy == 0:
                    return
                qx, qy = ax+(px-ax)/sx, ay+(py-ay)/sy
            else:
                c, s = math.cos(angle), math.sin(angle)
                rx, ry = px-ax, py-ay
                qx, qy = ax+rx*c+ry*s, ay-rx*s+ry*c

            ix, iy = np.floor(qx).astype(np.int64), np.floor(qy).astype(np.int64)
            valid = (ix >= 0) & (ix < w) & (iy >= 0) & (iy < h)
            src_idx = np.clip(iy, 0, h-1)*w + np.clip(ix, 0, w-1)
            valid &= selected[src_idx]
            dest = (yy*w+xx)[valid]
            src_idx = src_idx[valid]

            if dest.size:
                colors = src[src_idx]
                dst = out[dest].copy()
                sa, da = colors[:, 3:4], dst[:, 3:4]
                oa = sa + da*(1.0-sa)
                factor = da*(1.0-sa)
                safe = np.where(oa > 0, oa, 1.0)
                rgb = (colors[:, :3]*sa + dst[:, :3]*factor)/safe
                out[dest, :3] = np.where(oa > 0, rgb, 0.0)
                out[dest, 3] = oa[:, 0]
                pasted = set(map(int, np.unique(dest)))
        else:
            c, s = math.cos(angle), math.sin(angle)
            for y in range(by0, by1):
                for x in range(bx0, bx1):
                    px, py = x+0.5, y+0.5
                    if self.mode == 'MOVE':
                        qx, qy = px-dx, py-dy
                    elif self.mode == 'SCALE':
                        if sx == 0 or sy == 0:
                            continue
                        qx, qy = ax+(px-ax)/sx, ay+(py-ay)/sy
                    else:
                        rx, ry = px-ax, py-ay
                        qx, qy = ax+rx*c+ry*s, ay-rx*s+ry*c
                    ix, iy = math.floor(qx), math.floor(qy)
                    if not (0 <= ix < w and 0 <= iy < h):
                        continue
                    si = iy*w+ix
                    if si not in self.start_pixels:
                        continue
                    di = y*w+x
                    sp, dp = si*4, di*4
                    output[dp:dp+4] = array(
                        'f', alpha_over(output[dp:dp+4],
                                        source_data[sp:sp+4])
                    )
                    pasted.add(di)

        self.image.pixels.foreach_set(output)
        self.image.update()
        _selection["pixels"] = pasted
        _selection["transform_bounds"] = None

    def modal(self, context, event):
        if event.type == 'ESC':
            if self.transforming:
                restore(self.before, context)
            else:
                reset_selection(context)
            return {'CANCELLED'}
        if event.type == 'RIGHTMOUSE':
            if self.transforming:
                restore(self.before, context)
            else:
                _selection["drawing"] = None
            return {'CANCELLED'}

        if self.transforming:
            if event.type in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE'}:
                self.update_transform(event.mouse_region_x,
                                      event.mouse_region_y)
                context.area.tag_redraw()
            elif event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
                self.update_transform(event.mouse_region_x,
                                      event.mouse_region_y)
                self.apply_transform()
                record(self.before, self.image)
                context.area.tag_redraw()
                return {'FINISHED'}
            return {'RUNNING_MODAL'}

        if event.type in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE'}:
            x, y = event.mouse_region_x, event.mouse_region_y
            if (x-self.last[0])**2+(y-self.last[1])**2 >= 1:
                self.points.append(image_xy(self.region, x, y, self.image))
                self.last = (x, y)
            context.area.tag_redraw()
        elif event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            _selection["drawing"] = None
            pixels = rasterize(self.points, self.w, self.h)
            if len(pixels) < MIN_SELECTION_PIXELS or polygon_area(self.points) < 0.5:
                reset_selection(context)
            else:
                _selection.update(image=self.image, pixels=pixels,
                                 outline=list(self.points),
                                 transform_bounds=None)
            context.area.tag_redraw()
            return {'FINISHED'}
        return {'RUNNING_MODAL'}


class IMAGE_OT_pixel_deselect(bpy.types.Operator):
    bl_idname = "image.pixel_deselect"
    bl_label = "Deselect Pixels"

    def execute(self, context):
        reset_selection(context)
        return {'FINISHED'}


class IMAGE_OT_pixel_delete(bpy.types.Operator):
    bl_idname = "image.pixel_delete"
    bl_label = "Delete Selected Pixels"

    @classmethod
    def poll(cls, context):
        return selection_poll(context)

    def execute(self, context):
        image = context.space_data.image
        before = capture(image)
        data = read_pixels(image)
        zero = array('f', (0, 0, 0, 0))
        for i in _selection["pixels"]:
            data[i*4:i*4+4] = zero
        image.pixels.foreach_set(data)
        image.update()
        reset_selection(context)
        record(before, image)
        return {'FINISHED'}


class IMAGE_OT_pixel_copy(bpy.types.Operator):
    bl_idname = "image.pixel_copy"
    bl_label = "Copy Selected Pixels"

    @classmethod
    def poll(cls, context):
        return selection_poll(context)

    def execute(self, context):
        global _clipboard
        image = context.space_data.image
        before = capture(image)
        width = image.size[0]
        data = read_pixels(image)
        x0, x1, y0, y1 = pixel_bounds(_selection["pixels"], width)
        pixels = {}
        for i in _selection["pixels"]:
            x, y = i % width, i // width
            color = tuple(data[i*4:i*4+4])
            if color[3] > 0:
                pixels[(x-x0, y-y0)] = color
        _clipboard = {"width": x1-x0, "height": y1-y0,
                      "pixels": pixels}
        record(before, image)
        return {'FINISHED'}


class IMAGE_OT_pixel_cut(bpy.types.Operator):
    bl_idname = "image.pixel_cut"
    bl_label = "Cut Selected Pixels"

    @classmethod
    def poll(cls, context):
        return selection_poll(context)

    def execute(self, context):
        global _clipboard
        image = context.space_data.image
        before = capture(image)
        width = image.size[0]
        data = read_pixels(image)
        x0, x1, y0, y1 = pixel_bounds(_selection["pixels"], width)
        pixels = {}
        zero = array('f', (0, 0, 0, 0))
        for i in _selection["pixels"]:
            x, y = i % width, i // width
            color = tuple(data[i*4:i*4+4])
            if color[3] > 0:
                pixels[(x-x0, y-y0)] = color
            data[i*4:i*4+4] = zero
        _clipboard = {"width": x1-x0, "height": y1-y0,
                      "pixels": pixels}
        image.pixels.foreach_set(data)
        image.update()
        reset_selection(context)
        record(before, image)
        return {'FINISHED'}


class IMAGE_OT_pixel_paste(bpy.types.Operator):
    bl_idname = "image.pixel_paste"
    bl_label = "Paste Pixels"

    @classmethod
    def poll(cls, context):
        return bool(context.area and context.area.type == 'IMAGE_EDITOR'
                    and context.space_data.image and _clipboard
                    and _clipboard["pixels"])

    def invoke(self, context, event):
        self.mouse = event.mouse_region_x, event.mouse_region_y
        return self.execute(context)

    def execute(self, context):
        image, region = context.space_data.image, context.region
        if not region:
            return {'CANCELLED'}
        width, height = image.size[:]
        if hasattr(self, "mouse"):
            vx, vy = region.view2d.region_to_view(*self.mouse)
        else:
            vx, vy = region.view2d.region_to_view(
                region.width/2, region.height/2
            )
        ox = round(vx*width) - _clipboard["width"]//2
        oy = round(vy*height) - _clipboard["height"]//2
        before = capture(image)
        data = read_pixels(image)
        pasted = set()
        for (rx, ry), color in _clipboard["pixels"].items():
            x, y = ox+rx, oy+ry
            if color[3] > 0 and 0 <= x < width and 0 <= y < height:
                i = y*width+x
                data[i*4:i*4+4] = array('f', color)
                pasted.add(i)
        image.pixels.foreach_set(data)
        image.update()
        _selection.update(image=image, pixels=pasted, outline=[],
                          drawing=None, transform_bounds=None)
        record(before, image)
        context.area.tag_redraw()
        return {'FINISHED'}


class IMAGE_OT_pixel_undo_transform(bpy.types.Operator):
    bl_idname = "image.pixel_undo_transform"
    bl_label = "Undo Pixel Edit"

    def execute(self, context):
        if not _undo_history:
            return {'CANCELLED'}
        before, after = _undo_history.pop()
        restore(before, context)
        _redo_history.append((before, after))
        return {'FINISHED'}


class IMAGE_OT_pixel_redo_transform(bpy.types.Operator):
    bl_idname = "image.pixel_redo_transform"
    bl_label = "Redo Pixel Edit"

    def execute(self, context):
        if not _redo_history:
            return {'CANCELLED'}
        before, after = _redo_history.pop()
        restore(after, context)
        _undo_history.append((before, after))
        return {'FINISHED'}


class IMAGE_WST_pixel_lasso(bpy.types.WorkSpaceTool):
    bl_space_type = 'IMAGE_EDITOR'
    bl_context_mode = 'PAINT'
    bl_idname = "image.pixel_lasso_tool"
    bl_label = "Pixel Lasso"
    bl_description = "Lasso; center moves, corner handles scale, top rotates"
    bl_icon = "ops.generic.select_lasso"
    bl_keymap = (("image.pixel_lasso",
                  {"type": 'LEFTMOUSE', "value": 'PRESS'}, None),)


CLASSES = (
    IMAGE_OT_pixel_lasso, IMAGE_OT_pixel_deselect, IMAGE_OT_pixel_delete,
    IMAGE_OT_pixel_copy, IMAGE_OT_pixel_cut, IMAGE_OT_pixel_paste,
    IMAGE_OT_pixel_undo_transform, IMAGE_OT_pixel_redo_transform,
)


def register():
    global _draw_handle
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.utils.register_tool(IMAGE_WST_pixel_lasso, separator=True)
    keyconfig = bpy.context.window_manager.keyconfigs.addon
    if keyconfig:
        km = keyconfig.keymaps.new(name='Image', space_type='IMAGE_EDITOR')
        bindings = (
            ("image.pixel_delete", 'X', False, False),
            ("image.pixel_cut", 'X', True, False),
            ("image.pixel_copy", 'C', True, False),
            ("image.pixel_paste", 'V', True, False),
            ("image.pixel_undo_transform", 'Z', True, False),
            ("image.pixel_redo_transform", 'Z', True, True),
        )
        for op, key, ctrl, shift in bindings:
            item = km.keymap_items.new(
                op, type=key, value='PRESS', ctrl=ctrl, shift=shift
            )
            _addon_keymaps.append((km, item))
        item = km.keymap_items.new(
            "image.pixel_deselect", type='ESC', value='PRESS'
        )
        _addon_keymaps.append((km, item))
    _draw_handle = bpy.types.SpaceImageEditor.draw_handler_add(
        draw_overlay, (), 'WINDOW', 'POST_PIXEL'
    )


def unregister():
    global _draw_handle
    if _draw_handle is not None:
        bpy.types.SpaceImageEditor.draw_handler_remove(
            _draw_handle, 'WINDOW'
        )
        _draw_handle = None
    for km, item in _addon_keymaps:
        km.keymap_items.remove(item)
    _addon_keymaps.clear()
    bpy.utils.unregister_tool(IMAGE_WST_pixel_lasso)
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
    _undo_history.clear()
    _redo_history.clear()
    _selection.update(image=None, pixels=set(), outline=[],
                      drawing=None, transform_bounds=None)


if __name__ == "__main__":
    register()
