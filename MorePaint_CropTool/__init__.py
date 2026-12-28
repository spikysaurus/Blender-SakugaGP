bl_info = {
    "name": "MorePaint - Crop Tool",
    "author": "Sadewoo (Spikysaurus)",
    "version": (0, 0, 1),
    "blender": (5, 3, 0),
    "location": "Image Editor > Paint Toolbar",
    "description": "Crop or Expand Image",
    "doc_url": "https://spikysaurus.github.io/",
    "category": "Image",
}

import bpy
import gpu
import math
from gpu_extras.batch import batch_for_shader

_draw_handle = None
_box = None


def box_handles(bounds):
    left, bottom, right, top = bounds
    return [
        ("corner", "bl", (left, bottom)),
        ("corner", "br", (right, bottom)),
        ("corner", "tr", (right, top)),
        ("corner", "tl", (left, top)),
        ("edge", "left", (left, (bottom + top) / 2)),
        ("edge", "right", (right, (bottom + top) / 2)),
        ("edge", "bottom", ((left + right) / 2, bottom)),
        ("edge", "top", ((left + right) / 2, top)),
    ]


def draw_screen_lines(coords, color, width):
    if not coords:
        return
    shader = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
    batch = batch_for_shader(shader, 'LINES', {"pos": coords})
    viewport = gpu.state.viewport_get()
    shader.bind()
    shader.uniform_float("viewportSize", (viewport[2], viewport[3]))
    shader.uniform_float("lineWidth", width)
    shader.uniform_float("color", color)
    batch.draw(shader)


def draw_screen_points(coords, color, size):
    if not coords:
        return
    shader = gpu.shader.from_builtin('POINT_UNIFORM_COLOR')
    batch = batch_for_shader(shader, 'POINTS', {"pos": coords})
    gpu.state.point_size_set(size)
    shader.bind()
    shader.uniform_float("color", color)
    batch.draw(shader)
    gpu.state.point_size_set(1)


def draw_box():
    if not _box:
        return

    region = _box["region"]
    left, bottom, right, top = _box["bounds"]
    corners = [
        (left, bottom),
        (right, bottom),
        (right, top),
        (left, top),
    ]
    points = [
        region.view2d.view_to_region(x, y, clip=False)
        for x, y in corners
    ]

    edges = []
    for i in range(4):
        edges.extend((points[i], points[(i + 1) % 4]))

    handle_points = [
        region.view2d.view_to_region(*pos, clip=False)
        for _, _, pos in box_handles(_box["bounds"])
    ]

    gpu.state.blend_set('ALPHA')

    draw_screen_lines(edges, (0.0, 0.0, 0.0, 0.95), 5)
    draw_screen_lines(edges, (0.2, 0.7, 1.0, 1.0), 2)

    draw_screen_points(handle_points, (0.0, 0.0, 0.0, 1.0), 12)
    draw_screen_points(handle_points, (1.0, 1.0, 1.0, 1.0), 8)

    gpu.state.blend_set('NONE')


class IMAGE_OT_crop_expand_box(bpy.types.Operator):
    bl_idname = "image.crop_expand_box"
    bl_label = "Crop / Expand"
    bl_options = {'REGISTER', 'UNDO', 'BLOCKING'}

    @classmethod
    def poll(cls, context):
        return (context.area and context.area.type == 'IMAGE_EDITOR'
                and context.area.spaces.active.image is not None)

    def invoke(self, context, event):
        global _draw_handle, _box

        image = context.area.spaces.active.image
        width, height = image.size
        if width < 1 or height < 1:
            self.report({'ERROR'}, "Image has no pixel data")
            return {'CANCELLED'}

        _box = {
            "region": context.region,
            "bounds": [0.0, 0.0, 1.0, 1.0],
            "handle": None,
            "anchor": None,
            "dragging": False,
        }
        _draw_handle = bpy.types.SpaceImageEditor.draw_handler_add(
            draw_box, (), 'WINDOW', 'POST_PIXEL'
        )
        context.window_manager.modal_handler_add(self)
        context.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type == 'ESC' and event.value == 'PRESS':
            self.finish(context)
            return {'CANCELLED'}

        if event.type in {'RET', 'NUMPAD_ENTER'} and event.value == 'PRESS':
            bounds = tuple(_box["bounds"])
            self.finish(context)
            self.apply_box(context, bounds)
            return {'FINISHED'}

        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            self.pick_handle(event)
            return {'RUNNING_MODAL'}

        if event.type == 'MOUSEMOVE' and _box["dragging"]:
            self.move_handle(event)
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            _box["dragging"] = False
            return {'RUNNING_MODAL'}

        return {'RUNNING_MODAL'}

    def pick_handle(self, event):
        region = _box["region"]
        mx, my = event.mouse_region_x, event.mouse_region_y
        nearest = None
        nearest_dist = float("inf")

        for kind, name, pos in box_handles(_box["bounds"]):
            px, py = region.view2d.view_to_region(*pos, clip=False)
            dist = (px - mx) ** 2 + (py - my) ** 2
            if dist < nearest_dist:
                nearest_dist = dist
                nearest = (kind, name)

        if nearest and nearest_dist <= 20 ** 2:
            kind, name = nearest
            left, bottom, right, top = _box["bounds"]

            if kind == "corner":
                anchors = {
                    "bl": (right, top),
                    "br": (left, top),
                    "tr": (left, bottom),
                    "tl": (right, bottom),
                }
                _box["anchor"] = anchors[name]
            else:
                anchors = {
                    "left": right,
                    "right": left,
                    "bottom": top,
                    "top": bottom,
                }
                _box["anchor"] = anchors[name]

            _box["handle"] = (kind, name)
            _box["dragging"] = True
            self.move_handle(event)

    def move_handle(self, event):
        region = _box["region"]
        x, y = region.view2d.region_to_view(
            event.mouse_region_x, event.mouse_region_y
        )
        kind, name = _box["handle"]
        left, bottom, right, top = _box["bounds"]

        if kind == "corner":
            ax, ay = _box["anchor"]
            left, right = min(ax, x), max(ax, x)
            bottom, top = min(ay, y), max(ay, y)
        elif name in {"left", "right"}:
            left = min(_box["anchor"], x)
            right = max(_box["anchor"], x)
        elif name in {"bottom", "top"}:
            bottom = min(_box["anchor"], y)
            top = max(_box["anchor"], y)

        _box["bounds"] = [left, bottom, right, top]

    def finish(self, context):
        global _draw_handle, _box
        if _draw_handle:
            bpy.types.SpaceImageEditor.draw_handler_remove(
                _draw_handle, 'WINDOW'
            )
        _draw_handle = None
        _box = None
        if context.area:
            context.area.tag_redraw()

    def apply_box(self, context, bounds):
        old = context.area.spaces.active.image
        original_name = old.name
        sw, sh = old.size
        u0, v0, u1, v1 = bounds

        left = math.floor(u0 * sw)
        bottom = math.floor(v0 * sh)
        right = math.ceil(u1 * sw)
        top = math.ceil(v1 * sh)
        nw, nh = right - left, top - bottom

        if nw < 1 or nh < 1:
            self.report({'ERROR'}, "Crop box must be at least 1 × 1 pixel")
            return

        src = [0.0] * (sw * sh * 4)
        old.pixels.foreach_get(src)

        result = bpy.data.images.new(
            original_name + "_temp", nw, nh,
            alpha=True, float_buffer=old.is_float
        )
        dst = [0.0] * (nw * nh * 4)

        ix0, iy0 = max(left, 0), max(bottom, 0)
        ix1, iy1 = min(right, sw), min(top, sh)

        for y in range(iy0, iy1):
            count = ix1 - ix0
            src_at = (y * sw + ix0) * 4
            dst_at = ((y - bottom) * nw + ix0 - left) * 4
            dst[dst_at:dst_at + count * 4] = \
                src[src_at:src_at + count * 4]

        result.pixels.foreach_set(dst)
        result.update()

        context.area.spaces.active.image = result
        bpy.data.images.remove(old, do_unlink=True)
        result.name = original_name

        bpy.ops.image.view_all()


class IMAGE_WST_crop_expand(bpy.types.WorkSpaceTool):
    bl_space_type = 'IMAGE_EDITOR'
    bl_context_mode = 'PAINT'
    bl_idname = "image.crop_expand_tool"
    bl_label = "Crop"
    bl_description = "Resize the box, then press Enter to apply"
    bl_icon = "ops.transform.resize"
    bl_keymap = (
        ("image.crop_expand_box",
         {"type": 'LEFTMOUSE', "value": 'PRESS'}, None),
    )


def register():
    bpy.utils.register_class(IMAGE_OT_crop_expand_box)
    bpy.utils.register_tool(
        IMAGE_WST_crop_expand,
        separator=True,
        group=False,
    )


def unregister():
    bpy.utils.unregister_tool(IMAGE_WST_crop_expand)
    bpy.utils.unregister_class(IMAGE_OT_crop_expand_box)


if __name__ == "__main__":
    register()
