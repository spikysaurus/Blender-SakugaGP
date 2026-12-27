bl_info = {
    "name" : "SakugaGP - Flash Timeline",
    "author" : "Sadewoo (Spikysaurus)", 
    "description" : "Adds Flash-style Timeline to 3D Viewport",
    "blender" : (5, 3, 0),
    "version" : (0, 0, 0),
    "location" : "",
    "warning" : "",
    "doc_url": "https://spikysaurus.github.io/", 
    "tracker_url": "", 
    "category" : "Animation" 
}

import bpy, blf, gpu
from gpu_extras.batch import batch_for_shader

_handler = None
_running = False
ROW_HEIGHT, HEADER_HEIGHT, GUTTER_WIDTH, BAR_SIZE = 24, 24, 190, 16
YELLOW = (1, 1, 1, 1)

def scaled(v): return v * bpy.context.preferences.system.ui_scale
def get_gp_object(c):
    o = c.active_object
    return o if o and o.type in {"GREASEPENCIL", "GPENCIL"} else None

def rect(s, x1, y1, x2, y2, c):
    b = batch_for_shader(s, "TRI_FAN", {"pos": ((x1,y1),(x2,y1),(x2,y2),(x1,y2))})
    s.bind(); s.uniform_float("color", c); b.draw(s)

def line(s, x1, y1, x2, y2, c):
    b = batch_for_shader(s, "LINES", {"pos": ((x1,y1),(x2,y2))})
    s.bind(); s.uniform_float("color", c); b.draw(s)

def outline_rect(s, x1, y1, x2, y2, c):
    line(s,x1,y1,x2,y1,c); line(s,x2,y1,x2,y2,c)
    line(s,x2,y2,x1,y2,c); line(s,x1,y2,x1,y1,c)

def label(x, y, v, size=10, c=(0, 0, 0, 1)):
    blf.size(0, scaled(size))
    blf.color(0, *c)
    blf.position(0, x, y, 0)
    blf.draw(0, str(v))


def group_path(layer):
    g, p, seen = getattr(layer,"parent_group",None), [], set()
    while g:
        ptr = g.as_pointer()
        if ptr in seen: break
        seen.add(ptr); p.append(g); g = getattr(g,"parent_group",None)
    return p[::-1]

def timeline_rows(layers):
    rows, opened = [("root",None,0)], set()
    for i in reversed(range(len(layers))):
        layer = layers[i]; path = group_path(layer)
        for d, g in enumerate(path):
            ptr = g.as_pointer()
            if ptr not in opened:
                rows.append(("group",g,d)); opened.add(ptr)
        rows.append(("layer",layer,len(path),i))
    return rows

def frame_range(scene, zoom, offset):
    start, end = scene.frame_start, max(scene.frame_start+1,scene.frame_end)
    span = max(1,end-start); vs = max(1,round(span/zoom))
    a = start+round((span-vs)*max(0.,min(1.,offset)))
    return a,a+vs,start,end

def frame_x(f,a,b,l,r): return l+(f-a)/max(1,b-a)*(r-l)
def x_frame(x,a,b,l,r):
    return round(a+min(1.,max(0.,(x-l)/max(1,r-l)))*(b-a))

def layout(region, rows, op):
    rh, hd = scaled(ROW_HEIGHT*op.zoom), scaled(HEADER_HEIGHT*op.zoom)
    bar = scaled(BAR_SIZE); gutter = op.gutter or scaled(GUTTER_WIDTH*op.zoom)
    gutter = min(max(scaled(80),gutter),region.width-scaled(80))
    height = min(region.height,hd+rh*max(1,rows)+bar+scaled(8))
    visible = max(1,int(max(1,height-hd-bar)//rh))
    maximum = max(0,rows-visible); op.scroll = max(0,min(op.scroll,maximum))
    left, right = gutter, region.width-bar-scaled(4)
    return height,hd,rh,gutter,visible,maximum,left,right,bar,height-hd

def vbar_geometry(bottom,top,visible,total,scroll,xright):
    h = max(1,top-bottom); th = max(scaled(18),h*min(1.,visible/max(1,total)))
    travel = max(0,h-th); y = bottom+travel*scroll/max(1,total-visible)
    return xright-scaled(BAR_SIZE),bottom,xright,top,y,y+th

def hbar_geometry(left,right,zoom,offset,y):
    w = max(1,right-left); tw = max(scaled(24),w/max(1.,zoom))
    x = left+max(0,w-tw)*max(0.,min(1.,offset))
    return left,y,right,y+scaled(BAR_SIZE),x,x+tw

def timeline_action_buttons(height):
    labels = ("Add Key", "Remove Key", "Add Layer", "Remove Layer", "Set KEY","Set EXTREME","Set Start","Set End")
    font_size = scaled(10)
    pad_x = scaled(10)
    gap = scaled(6)
    h = scaled(22)
    y = height + scaled(3)
    x = scaled(8)

    blf.size(0, font_size)
    buttons = []

    for text in labels:
        text_w, _ = blf.dimensions(0, text)
        w = text_w + 2 * pad_x
        buttons.append((x, y, x + w, y + h))
        x += w + gap

    return tuple(buttons)

def reorder_group_siblings(groups, group, target):
    parent = getattr(group, "parent_group", None)
    if getattr(target, "parent_group", None) != parent:
        return

    siblings = [g for g in groups if getattr(g, "parent_group", None) == parent]
    if group not in siblings or target not in siblings:
        return

    cur, dst = siblings.index(group), siblings.index(target)
    for _ in range(abs(dst - cur)):
        groups.move(group, "UP" if dst < cur else "DOWN")
        
def reorder_in_group(layers,layer,target):
    sib = [x for x in layers if getattr(x,"parent_group",None)==getattr(layer,"parent_group",None)]
    if layer not in sib or target not in sib: return
    cur,dst = sib.index(layer),sib.index(target)
    for _ in range(abs(dst-cur)): layers.move(layer,"DOWN" if dst<cur else "UP")

def draw_timeline():
    c = bpy.context; area, region, obj = c.area,c.region,get_gp_object(c)
    if not area or area.type!="VIEW_3D" or not region or region.type!="WINDOW" or not obj: return
    op = ANIM_OT_gp_flash_timeline; layers = list(getattr(obj.data,"layers",()))
    rows = timeline_rows(layers); active = getattr(obj.data.layers,"active",None)
    height,header,rh,gutter,visible,maximum,left,right,bb,bt = layout(region,len(rows),op)
    a,b,_,_ = frame_range(c.scene,op.frame_zoom,op.frame_offset)
    s = gpu.shader.from_builtin("UNIFORM_COLOR")
    rect(s,0,0,region.width,height,(.79,.80,.81,.98))
    rect(s,0,height-header,region.width,height,(.67,.69,.71,1))
    line(s,0,height,region.width,height,(.35,.36,.37,1))
    line(s,0,0,region.width,0,(.35,.36,.37,1))
    line(s,gutter,0,gutter,height,(.38,.39,.40,1))

    step = max(1,round((b-a)/max(1,(right-left)/scaled(60))))
    f = ((a+step-1)//step)*step
    while f<=b:
        x = frame_x(f,a,b,left,right)
        line(s,x,bb,x,height,(.68,.69,.70,1));
        label(x+scaled(3),height-scaled(16),f,9)
        f += step

    for vi in range(min(visible,len(rows)-op.scroll)):
        idx = op.scroll+vi; top = height-header-vi*rh; bot = top-rh
        kind,item,depth,*_ = rows[idx]
        rect(s,0,bot,region.width,top,(.92,.93,.94,1) if idx%2==0 else (.85,.86,.87,1))
        rect(s,0,bot,gutter,top,(.86,.87,.88,1)); line(s,0,bot,region.width,bot,(.64,.65,.66,1))
        indent = scaled(8+depth*12)
        if kind=="root": label(indent,bot+rh*.32,"Root / Ungrouped")
        elif kind == "group":label(indent, bot + rh * .32, f"📂 {item.name}")

        else:
            label(scaled(5),bot+rh*.32,"↕",12,(.25,.27,.30,1))
            label(indent+scaled(16),bot+rh*.32,item.name)
            frames = sorted((k for k in getattr(item,"frames",())
                             if getattr(k,"frame_number",None) is not None),
                            key=lambda k:k.frame_number)
            for i, key in enumerate(frames):
                n = key.frame_number
                if a <= n <= b:
                    frame_pos = frame_x(n, a, b, left, right)
                    marker_x = frame_pos + scaled(6)

                    nxt = frames[i + 1].frame_number if i + 1 < len(frames) else b + 1
                    x1 = max(left, frame_pos)
                    x2 = min(right, frame_x(nxt, a, b, left, right))

                    if x2 > x1:
                        outline_rect(s, x1, bot, x2, top, (0, 0, 0, 1))

                    mark = "〇" if getattr(key, "keyframe_type", "") == "EXTREME" else "⬤"
                    label(
                        marker_x,
                        bot + rh * .38 + scaled(-2),
                        mark,
                        7,
                        (.08, .08, .08, 1),
                    )

            if item==active and frames:
                current = c.scene.frame_current
                key = next((k for k in reversed(frames) if k.frame_number<=current),None)
                if key:
                    start = key.frame_number
                    nxt = next((k.frame_number for k in frames if k.frame_number>start),b+1)
                    x1,x2 = max(left,frame_x(start,a,b,left,right)),min(right,frame_x(nxt,a,b,left,right))
                    if x2>x1: outline_rect(s,x1,bot,x2,top,YELLOW)
            if item==active:
                outline_rect(s,scaled(1),bot+scaled(1),gutter-scaled(1),top-scaled(1),YELLOW)

    px = frame_x(c.scene.frame_current,a,b,left,right)
    line(s,px,bb,px,height,(.90,.12,.10,1))
    rect(s,px-scaled(5),height-scaled(8),px+scaled(5),height,(.90,.12,.10,1))
    rect(s,left,0,right,bb,(.34,.37,.40,1))
    rect(s,region.width-scaled(BAR_SIZE),bb,region.width,bt,(.34,.37,.40,1))
    g = vbar_geometry(bb,bt,visible,len(rows),op.scroll,region.width)
    rect(s,g[0],g[1],g[2],g[3],(.34,.37,.40,1)); rect(s,g[0],g[4],g[2],g[5],(.70,.71,.72,1))
    g = hbar_geometry(left,right,op.frame_zoom,op.frame_offset,0)
    rect(s,g[0],g[1],g[2],g[3],(.34,.37,.40,1)); rect(s,g[4],g[1],g[5],g[3],(.70,.71,.72,1))

    add_btn, remove_btn,add_layer_btn,remove_layer_btn,set_KEY_btn,set_EXTREME_btn,set_start_btn,set_end_btn = timeline_action_buttons(height)
    row_top = height + scaled(28)

    rect(s, 0, height, region.width, row_top, (.67, .69, .71, 1))

    for box, text in ((add_btn, "Add Key"), 
                        (remove_btn, "Remove Key"),
                        (add_layer_btn, "Add Layer"),
                        (remove_layer_btn, "Remove Layer"),
                        (set_KEY_btn, "Set KEY"),
                        (set_EXTREME_btn, "Set EXTREME"),
                        (set_start_btn, "Set Start"),
                        (set_end_btn, "Set End")):
                        
        x1, y1, x2, y2 = box
        rect(s, x1, y1, x2, y2, (.72, .76, .80, 1))

        blf.size(0, scaled(10))
        text_w, text_h = blf.dimensions(0, text)

        tx = x1 + ((x2 - x1) - text_w) / 2
        ty = y1 + ((y2 - y1) - text_h) / 2
        label(tx, ty, text, 10, c=(0, 0, 0, 1))




class ANIM_OT_gp_flash_timeline(bpy.types.Operator):
    bl_idname = "anim.gp_flash_timeline"
    bl_label = "Toggle Flash Timeline"

    zoom = 1.
    scroll = 0
    gutter = 0
    frame_zoom = 1.
    frame_offset = 0.

    def invoke(self, c, e):
        global _handler, _running, _modal_instance

        # Clicking the header button again stops the running timeline.
        if _running:
            if _modal_instance:
                _modal_instance.finish(c)
            return {"CANCELLED"}

        if not get_gp_object(c):
            self.report({"WARNING"}, "Select a Grease Pencil object first")
            return {"CANCELLED"}

        type(self).zoom, type(self).scroll, type(self).gutter = 1., 0, 0
        type(self).frame_zoom, type(self).frame_offset = 1., 0.

        self._scrubbing = self._resize = False
        self._drag_key = self._drag_layer = None
        self._drag_key_layer = None
        self._drag_key_frame = None
        self._vdrag = self._hdrag = self._list_drag = None

        self._timer = c.window_manager.event_timer_add(.1, window=c.window)
        _handler = bpy.types.SpaceView3D.draw_handler_add(
            draw_timeline, (), "WINDOW", "POST_PIXEL"
        )

        _modal_instance = self
        _running = True
        c.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def finish(self, c):
        global _handler, _running, _modal_instance

        if self._timer:
            c.window_manager.event_timer_remove(self._timer)
            self._timer = None

        if _handler:
            bpy.types.SpaceView3D.draw_handler_remove(_handler, "WINDOW")
            _handler = None

        _running = False
        _modal_instance = None

        for area in c.window.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()

    def modal(self,c,e):
        global _handler

        if e.type in {"ESC","RIGHTMOUSE"}:
            self.finish(c)
            return {"CANCELLED"}

        if e.type=="SPACE" and e.value=="PRESS" and e.ctrl:
            win = c.window
            area = next((a for a in win.screen.areas
                         if a.x<=e.mouse_x<a.x+a.width
                         and a.y<=e.mouse_y<a.y+a.height),None)
            if not area:
                return {"RUNNING_MODAL"}

            self.finish(c)
            with c.temp_override(window=win,area=area):
                bpy.ops.screen.screen_full_area()

            def restart():
                ar = next((a for a in win.screen.areas if a.type=="VIEW_3D"),None)
                if ar:
                    reg = next((r for r in ar.regions if r.type=="WINDOW"),None)
                    if reg:
                        with bpy.context.temp_override(
                                window=win,screen=win.screen,area=ar,region=reg):
                            bpy.ops.anim.gp_flash_timeline("INVOKE_DEFAULT")
                return None

            bpy.app.timers.register(restart,first_interval=.3)
            return {"CANCELLED"}


        if e.type=="TIMER":
            for a in c.window.screen.areas:
                if a.type=="VIEW_3D": a.tag_redraw()
            active = (self._scrubbing or self._drag_key is not None or
                      self._drag_layer is not None or self._resize or
                      self._vdrag is not None or self._hdrag is not None or
                      self._list_drag is not None)
            return {"RUNNING_MODAL"} if active else {"PASS_THROUGH"}

        area = c.area if c.area and c.area.type=="VIEW_3D" else next(
            (a for a in c.window.screen.areas if a.type=="VIEW_3D"),None)
        if not area: return {"PASS_THROUGH"}

        region = c.region if c.area==area and c.region and c.region.type=="WINDOW" else next(
            (r for r in area.regions if r.type=="WINDOW"),None)
        obj = get_gp_object(c)
        if not region or not obj: return {"PASS_THROUGH"}

        layers = obj.data.layers
        rows = timeline_rows(layers)
        height,header,rh,gutter,visible,maximum,left,right,bb,bt = layout(
            region,len(rows),type(self))
        a,b,_,_ = frame_range(
            c.scene,type(self).frame_zoom,type(self).frame_offset)
        bar = scaled(BAR_SIZE)
        x,y = e.mouse_region_x,e.mouse_region_y
        active_drag = (self._scrubbing or self._drag_key is not None or
                       self._drag_layer is not None or self._resize or
                       self._vdrag is not None or self._hdrag is not None or
                       self._list_drag is not None)

        if e.type in {"WHEELUPMOUSE","WHEELDOWNMOUSE"}:
            if not (0<=x<=region.width and 0<=y<=height):
                return {"PASS_THROUGH"}
            d = -1 if e.type=="WHEELUPMOUSE" else 1
            if e.ctrl:
                type(self).frame_zoom = min(
                    20.,max(1.,type(self).frame_zoom*(1.1 if d<0 else 1/1.1)))
            else:
                type(self).scroll = max(0,min(maximum,type(self).scroll+d*3))
            area.tag_redraw()
            return {"RUNNING_MODAL"}

        if e.type in {"MIDDLEMOUSE","LEFTMOUSE"} and e.value=="PRESS":
            if e.type=="MIDDLEMOUSE" or e.alt or e.shift:
                if 0<=x<=region.width and 0<=y<=height:
                    self._list_drag = (y,type(self).scroll)
                    return {"RUNNING_MODAL"}
                return {"PASS_THROUGH"}

        if e.type == "LEFTMOUSE" and e.value == "PRESS":
            if y < bar and left <= x <= right:
                g = hbar_geometry(
                    left, right, type(self).frame_zoom, type(self).frame_offset, 0
                )
                travel = max(1, (right - left) - (g[5] - g[4]))
                if g[4] <= x <= g[5]:
                    self._hdrag = (x, type(self).frame_offset)
                else:
                    type(self).frame_offset = max(
                        0., min(1., (x - left - (g[5] - g[4]) / 2) / travel)
                    )
                    self._hdrag = (x, type(self).frame_offset)
                return {"RUNNING_MODAL"}

            if bb <= y <= bt and x >= region.width - bar:
                g = vbar_geometry(
                    bb, bt, visible, len(rows), type(self).scroll, region.width
                )
                travel = max(1, (bt - bb) - (g[5] - g[4]))
                if g[4] <= y <= g[5]:
                    self._vdrag = (y, type(self).scroll)
                else:
                    f = max(0., min(1., (bt - y - (g[5] - g[4]) / 2) / travel))
                    type(self).scroll = round(f * maximum)
                    self._vdrag = (y, type(self).scroll)
                return {"RUNNING_MODAL"}

            add_btn, remove_btn, add_layer_btn, remove_layer_btn,set_KEY_btn,set_EXTREME_btn,set_start_btn,set_end_btn = timeline_action_buttons(height)
                        
            if height <= y <= height + scaled(28):
                layer = obj.data.layers.active
                frame = c.scene.frame_current

                if (layer and add_btn[0] <= x <= add_btn[2]
                        and add_btn[1] <= y <= add_btn[3]):
                    if not any(f.frame_number == frame for f in layer.frames):
                        layer.frames.new(frame)
                    area.tag_redraw()
                    return {"RUNNING_MODAL"}

                if (layer and remove_btn[0] <= x <= remove_btn[2]
                        and remove_btn[1] <= y <= remove_btn[3]):
                    key = next(
                        (f for f in layer.frames if f.frame_number == frame),
                        None,
                    )
                    if key:
                        layer.frames.remove(key.frame_number)
                    area.tag_redraw()
                    return {"RUNNING_MODAL"}

                if (add_layer_btn[0] <= x <= add_layer_btn[2]
                        and add_layer_btn[1] <= y <= add_layer_btn[3]):
                    bpy.ops.grease_pencil.layer_add()
                    return {"RUNNING_MODAL"}
                
                if (remove_layer_btn[0] <= x <= remove_layer_btn[2]
                        and remove_layer_btn[1] <= y <= remove_layer_btn[3]):
                    bpy.ops.grease_pencil.layer_remove()
                    return {"RUNNING_MODAL"}
                
                if (set_KEY_btn[0] <= x <= set_KEY_btn[2]
                        and set_KEY_btn[1] <= y <= set_KEY_btn[3]):
                    layer = obj.data.layers.active
                    frame_number = c.scene.frame_current
                    key = next(
                        (f for f in layer.frames if f.frame_number == frame_number),
                        None,
                    ) if layer else None

                    if key:
                        key.keyframe_type = "KEYFRAME"
                        area.tag_redraw()

                    return {"RUNNING_MODAL"}
                
                if (set_EXTREME_btn[0] <= x <= set_EXTREME_btn[2]
                        and set_EXTREME_btn[1] <= y <= set_EXTREME_btn[3]):
                    layer = obj.data.layers.active
                    frame_number = c.scene.frame_current
                    key = next(
                        (f for f in layer.frames if f.frame_number == frame_number),
                        None,
                    ) if layer else None

                    if key:
                        key.keyframe_type = "EXTREME"
                        area.tag_redraw()
                    return {"RUNNING_MODAL"}
                
                if (set_start_btn[0] <= x <= set_start_btn[2]
                        and set_start_btn[1] <= y <= set_start_btn[3]):
                    c.scene.frame_start = c.scene.frame_current
                    area.tag_redraw()
                    return {"RUNNING_MODAL"}

                if (set_end_btn[0] <= x <= set_end_btn[2]
                        and set_end_btn[1] <= y <= set_end_btn[3]):
                    c.scene.frame_end = c.scene.frame_current
                    area.tag_redraw()
                    return {"RUNNING_MODAL"}

                return {"PASS_THROUGH"}

            if not 0 <= y <= height:
                return {"PASS_THROUGH"}

            if abs(x - gutter) <= scaled(5) and y >= bar:
                self._resize = True
                return {"RUNNING_MODAL"}

            if y >= height - header and x >= gutter:
                c.scene.frame_set(x_frame(x, a, b, left, right))
                self._scrubbing = True
                return {"RUNNING_MODAL"}

            vi = int((height - header - y) // rh)
            ri = type(self).scroll + vi
            if not 0 <= vi < visible or not 0 <= ri < len(rows):
                return {"PASS_THROUGH"}

            row = rows[ri]
            if row[0] != "layer":
                return {"PASS_THROUGH"}

            layer = row[1]

            if x < gutter:
                self._drag_layer = layer
                return {"RUNNING_MODAL"}

            frames = sorted(
                (
                    k for k in getattr(layer, "frames", ())
                    if getattr(k, "frame_number", None) is not None
                ),
                key=lambda k: k.frame_number,
            )

            hit_radius = scaled(7)
            for key in frames:
                n = key.frame_number
                marker_x = frame_x(n, a, b, left, right) + scaled(7)

                if abs(x - marker_x) <= hit_radius:
                    obj.data.layers.active = layer
                    c.scene.frame_set(n)
                    self._drag_key = key
                    self._drag_key_layer = layer
                    self._drag_key_frame = key.frame_number
                    return {"RUNNING_MODAL"}

            return {"PASS_THROUGH"}


        if e.type=="MOUSEMOVE":
            if self._hdrag is not None:
                sx,so = self._hdrag
                g = hbar_geometry(left,right,type(self).frame_zoom,
                                  type(self).frame_offset,0)
                travel = max(1,(right-left)-(g[5]-g[4]))
                type(self).frame_offset = max(0.,min(1.,so+(x-sx)/travel))
            elif self._vdrag is not None:
                sy,ss = self._vdrag
                g = vbar_geometry(bb,bt,visible,len(rows),
                                  type(self).scroll,region.width)
                travel = max(1,(bt-bb)-(g[5]-g[4]))
                type(self).scroll = max(
                    0,min(maximum,round(ss-(y-sy)*maximum/travel)))
            elif self._list_drag is not None:
                sy,ss = self._list_drag
                type(self).scroll = max(
                    0,min(maximum,round(ss+(sy-y)/max(1,rh))))
            elif self._resize:
                type(self).gutter = x
            elif self._scrubbing:
                c.scene.frame_set(x_frame(x,a,b,left,right))
            elif self._drag_key is not None:
                try:
                    frames = self._drag_key_layer.frames
                    old_frame = self._drag_key_frame
                    new_frame = x_frame(x, a, b, left, right)

                    if new_frame != old_frame:
                        # Don't overwrite an existing keyframe.
                        if not any(f.frame_number == new_frame for f in frames):
                            frames.copy(old_frame, new_frame)
                            frames.remove(old_frame)
                            self._drag_key_frame = new_frame
                except (AttributeError, TypeError, RuntimeError) as err:
                    self.report({"WARNING"}, f"Keyframe move failed: {err}")
                    self._drag_key = self._drag_key_layer = None
                    self._drag_key_frame = None

            elif self._drag_layer is not None:
                i = max(0,min(int((height-header-y)//rh)+type(self).scroll,
                              len(rows)-1))
                target = rows[i]
                layer = self._drag_layer
                try:
                    if target[0]=="root":
                        dest,target_layer = None,None
                    elif target[0]=="group":
                        dest,target_layer = target[1],None
                    else:
                        target_layer = target[1]
                        dest = getattr(target_layer,"parent_group",None)
                    if dest!=getattr(layer,"parent_group",None):
                        layers.move_to_layer_group(layer,dest)
                    if target_layer and target_layer!=layer:
                        reorder_in_group(layers,layer,target_layer)
                except (AttributeError,TypeError,RuntimeError) as err:
                    self.report({"WARNING"},f"Could not move layer: {err}")
                    self._drag_layer = None
            area.tag_redraw()
            return {"RUNNING_MODAL"} if active_drag else {"PASS_THROUGH"}

        if e.type in {"LEFTMOUSE","MIDDLEMOUSE"} and e.value=="RELEASE":
            self._hdrag = self._vdrag = self._list_drag = None
            self._scrubbing = self._resize = False
            self._drag_key = self._drag_layer = None
            return {"RUNNING_MODAL"}

        return {"PASS_THROUGH"}

def draw_gp_flash_timeline(self, c):
    self.layout.operator(
        "anim.gp_flash_timeline",
        text="Hide Timeline" if _running else "Show Timeline",
    )

def register():
    bpy.utils.register_class(ANIM_OT_gp_flash_timeline)
    bpy.types.VIEW3D_HT_tool_header.prepend(draw_gp_flash_timeline)


def unregister():
    global _handler, _running

    bpy.types.VIEW3D_HT_tool_header.remove(draw_gp_flash_timeline)

    if _handler:
        bpy.types.SpaceView3D.draw_handler_remove(_handler, "WINDOW")
        _handler = None

    _running = False
    bpy.utils.unregister_class(ANIM_OT_gp_flash_timeline)


if __name__ == "__main__":
    register()
