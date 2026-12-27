bl_info = {
    "name" : "SakugaGP - XSheet",
    "author" : "Sadewoo (Spikysaurus)", 
    "description" : "Adds XSheet to 3D Viewport",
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

_handler = _modal_instance = None
_running = False
ROW_H, HEADER_H, SLIDER_H, BUTTON_H, BAR_SIZE = 24, 34, 24, 24, 12
FRAME_COL_W = 24
_panel_w, _panel_h, _col_w = 164, 364, 24
_slider_value = (_col_w - 16) / 84
_slider_text = ""
_frame_offset, _layer_offset = 1, 0
_jump_w, _jump_h = 90, 364


def scale(v): return v * bpy.context.preferences.system.ui_scale
def clamp(v, lo, hi): return max(lo, min(hi, v))


def gp_object(context):
    obj = context.active_object
    return obj if obj and obj.type == "GREASEPENCIL" else None


def rect(shader, x1, y1, x2, y2, color):
    if x2 <= x1 or y2 <= y1: return
    b = batch_for_shader(shader, "TRI_FAN", {
        "pos": ((x1,y1),(x2,y1),(x2,y2),(x1,y2))
    })
    shader.bind()
    shader.uniform_float("color", color)
    b.draw(shader)


def line(shader, x1, y1, x2, y2, color):
    b = batch_for_shader(shader, "LINES", {"pos": ((x1,y1),(x2,y2))})
    shader.bind()
    shader.uniform_float("color", color)
    b.draw(shader)


def outline(shader, x1, y1, x2, y2, color, width=1.0):
    gpu.state.line_width_set(width)
    try:
        line(shader,x1,y1,x2,y1,color); line(shader,x2,y1,x2,y2,color)
        line(shader,x2,y2,x1,y2,color); line(shader,x1,y2,x1,y1,color)
    finally:
        gpu.state.line_width_set(1.0)


def label(x, y, text, size=10, color=(0,0,0,1)):
    blf.size(0, scale(size)); blf.color(0,*color)
    blf.position(0,x,y,0); blf.draw(0,str(text))


def layout(region, n, scene):
    left, tb = scale(6), scale(5)
    bottom = tb + scale(BUTTON_H+10)
    width = max(scale(1), _panel_w * scale(1))
    right = left+width
    top = max(bottom+scale(90),
              min(region.height-scale(8), bottom+_panel_h*scale(1)))
    hh, bar = scale(HEADER_H+SLIDER_H), scale(BAR_SIZE)
    fw, cw = scale(FRAME_COL_W), scale(_col_w)
    dl, dr = left+fw, right-bar
    rb, rt, rh = bottom+bar+scale(4), top-hh, scale(ROW_H)
    vr = max(1, int(max(0,rt-rb)//rh))
    vc = max(1, int(max(0,dr-dl)//cw))
    return dict(left=left,right=right,bottom=bottom,top=top,tb=tb,
                hh=hh,bar=bar,fw=fw,cw=cw,dl=dl,dr=dr,rb=rb,rt=rt,
                rh=rh,vr=vr,vc=vc,
                mf=max(scene.frame_start,scene.frame_end-vr+1),
                mo=max(0,n-vc))
def jump_panel(region):
    L = layout(region, 0, bpy.context.scene)
    gap = scale(6)
    left = min(L["right"] + gap, region.width - scale(_jump_w) - scale(6))
    left = max(scale(6), left)
    bottom = L["bottom"]
    width, height = scale(_jump_w), scale(_jump_h)
    return {
        "left": left, "right": left + width,
        "bottom": bottom, "top": bottom + height,
        "grip": scale(14),
    }


def slider_bounds(L):
    x1 = L["dl"] + scale(80)
    x2 = L["dr"] - scale(5)
    return (L["dl"] + scale(4) if x2 <= x1 else x1), x2

def set_width(v):
    global _slider_value, _col_w
    _slider_value = clamp(float(v),0,1)
    _col_w = round(16+84*_slider_value)


def width_from_x(L,x):
    a,b = slider_bounds(L)
    set_width((x-a)/max(1,b-a))


def thumb(a,b,visible,total,offset,reverse=False):
    length=max(1,b-a)
    size=min(length,max(scale(18),length*min(1,visible/max(1,total))))
    travel=max(0,length-size); maximum=max(0,total-visible)
    ratio=offset/maximum if maximum else 0
    if reverse: ratio=1-ratio
    pos=a+travel*ratio
    return pos,pos+size


def buttons(left,bottom):
    names=("Add Key","Remove Key","Add Layer","Remove Layer","Layer Down","Layer Up",
           "Set KEY","Set EXTREME","Set Start","Set End")
    result,x={},left
    for name in names:
        blf.size(0,scale(9)); w=blf.dimensions(0,name)[0]+scale(14)
        result[name]=(x,bottom+scale(2),x+w,bottom+scale(2+BUTTON_H))
        x+=w+scale(4)
    return result

def draw_xsheet():
    c = bpy.context
    if not c.area or c.area.type != "VIEW_3D" or not c.region or c.region.type != "WINDOW":
        return
    obj = gp_object(c)
    if not obj:
        return

    layers, scene = list(obj.data.layers), c.scene
    L = layout(c.region, len(layers), scene)
    s = gpu.shader.from_builtin("UNIFORM_COLOR")
    left, right, bottom, top = (L[k] for k in ("left", "right", "bottom", "top"))
    dl, dr, rb, rt, rh, cw = (L[k] for k in ("dl", "dr", "rb", "rt", "rh", "cw"))
    header_color = (.57, .60, .63, 1)

    rect(s, left, bottom, right, top, (.77, .79, .81, .98))
    rect(s, left, top - L["hh"], right, top, header_color)

    sb = top - scale(SLIDER_H)
    sx1, sx2 = slider_bounds(L)
    sy = sb + scale(SLIDER_H * .5)
    label(dl + scale(5), sb + scale(7), "Cells Width", 9)
    tx = sx1 + _slider_value * max(1, sx2 - sx1)
    rect(s, sx1, sy - scale(2), sx2, sy + scale(2), (.30, .32, .34, 1))
    rect(s, sx1, sy - scale(2), tx, sy + scale(2), (.28, .52, .76, 1))
    rect(s, tx - scale(4), sy - scale(6), tx + scale(4), sy + scale(6), (.88, .89, .90, 1))

    hb = top - L["hh"]
    label(left + scale(2), hb + scale(11), "Fr", 10)
    for col in range(L["vc"]):
        i = _layer_offset + col
        if i < len(layers):
            label(dl + col * cw + scale(6), hb + scale(11), layers[i].name, 10)

    for row in range(L["vr"]):
        frame = _frame_offset + row
        y2, y1 = rt - row * rh, rt - (row + 1) * rh
        if y1 < rb:
            break
        row_color = (.93, .94, .95, 1) if row % 2 == 0 else (.85, .87, .88, 1)
        rect(s, left, y1, dl, y2, header_color)
        rect(s, dl, y1, dr, y2, row_color)
        if frame == scene.frame_current:
            rect(s, dl, y1, dr, y2, (.96, .78, .25, .22))
        line(s, left, y1, dr, y1, (.67, .68, .69, 1))
        label(left + scale(2), y1 + scale(7), frame, 9)

    active_layer = obj.data.layers.active
    visible_start = _frame_offset
    visible_end = min(_frame_offset + L["vr"] - 1, scene.frame_end)

    for col in range(L["vc"]):
        i = _layer_offset + col
        if i >= len(layers):
            break

        layer = layers[i]
        fs = sorted(layer.frames, key=lambda k: k.frame_number)
        x1 = dl + col * cw
        x2 = min(dr, dl + (col + 1) * cw)
        sequence = 0

        for index, key in enumerate(fs):
            is_extreme = key.keyframe_type == "EXTREME"
            if not is_extreme:
                sequence += 1
            key_label = "X" if is_extreme else str(sequence)

            f = key.frame_number
            nxt = (
                fs[index + 1].frame_number
                if index + 1 < len(fs)
                else scene.frame_end + 1
            )

            # Skip only when the held span is completely outside the view.
            if nxt <= visible_start or f > visible_end:
                continue

            draw_start = max(f, visible_start)
            draw_end = min(nxt - 1, visible_end)
            yt = rt - (draw_start - visible_start) * rh
            yb = max(rb, rt - (draw_end - visible_start + 1) * rh)

            if key.keyframe_type == "KEYFRAME":
                rect(s, x1, yb, x2, yt, (.28, .30, .32, 1))

            active = (
                active_layer is not None
                and layer.as_pointer() == active_layer.as_pointer()
                and f <= scene.frame_current < nxt
            )
            edge = (1.0, .72, .12, 1) if active else (.20, .22, .24, 1)
            inset = scale(1)
            outline(
                s, x1 + inset, yb + inset, x2 - inset, yt - inset,
                edge, width=1.0
            )

            # Keep the label and drag handle hidden when the keyframe's
            # starting cell is scrolled out of view. The clipped hold span
            # remains visible above.
            if visible_start <= f <= visible_end:
                key_y_top = rt - (f - visible_start) * rh
                number_color = (
                    (1, 1, 1, 1)
                    if key.keyframe_type == "KEYFRAME"
                    else (0, 0, 0, 1)
                )
                label(
                    x1 + scale(4),
                    key_y_top - rh + scale(7),
                    key_label,
                    9,
                    number_color,
                )
                # Draw the keyframe cell's drag handle here, if it is
                # rendered by this function.

    cr = scene.frame_current - _frame_offset
    if 0 <= cr < L["vr"]:
        y = rt - cr * rh - rh / 2
        line(s, left, y, dr, y, (.88, .10, .08, 1))
        rect(
            s, left - scale(2), y - scale(4),
            left + scale(3), y + scale(4), (.88, .10, .08, 1)
        )

    total = max(1, scene.frame_end - scene.frame_start + 1)
    rect(s, dr, rb, right, rt, (.36, .38, .40, 1))
    off = clamp(_frame_offset - scene.frame_start, 0, max(0, total - L["vr"]))
    v1, v2 = thumb(rb, rt, L["vr"], total, off, reverse=True)
    rect(s, dr + scale(2), v1, right - scale(2), v2, (.82, .84, .86, 1))

    hy1, hy2 = bottom + scale(1), bottom + scale(BAR_SIZE - 1)
    rect(s, dl, hy1, dr, hy2, (.36, .38, .40, 1))
    h1, h2 = thumb(dl, dr, L["vc"], max(1, len(layers)), _layer_offset)
    rect(s, h1, hy1 + scale(2), h2, hy2 - scale(2), (.82, .84, .86, 1))

    for name, (x1, y1, x2, y2) in buttons(left, L["tb"]).items():
        rect(s, x1, y1, x2, y2, (.75, .78, .80, 1))
        blf.size(0, scale(9))
        tw, th = blf.dimensions(0, name)
        label(
            x1 + (x2 - x1 - tw) / 2,
            y1 + (y2 - y1 - th) / 2,
            name,
            9,
        )

    g = scale(12)
    rect(s, right - g, top - g, right, top, (.34, .37, .40, 1))
    line(
        s, right - g * .7, top - scale(2),
        right - scale(2), top - g * .7, (.9, .91, .92, 1)
    )
    line(
        s, right - g * .48, top - scale(2),
        right - scale(2), top - g * .48, (.9, .91, .92, 1)
    )

    draw_jump_panel()


def draw_jump_panel():
    c = bpy.context
    if not c.area or c.area.type != "VIEW_3D" or not c.region:
        return

    P = jump_panel(c.region)
    s = gpu.shader.from_builtin("UNIFORM_COLOR")
    rect(s, P["left"], P["bottom"], P["right"], P["top"],
         (.77, .79, .81, .98))
    rect(s, P["left"], P["top"] - scale(HEADER_H),
         P["right"], P["top"], (.57, .60, .63, 1))
    label(P["left"] + scale(7), P["top"] - scale(23),
          "Big Buttons", 10)

    pad, gap = scale(8), scale(6)
    full_h = min(
        P["right"] - P["left"] - 2 * pad,
        (P["top"] - P["bottom"] - scale(HEADER_H)
         - 2 * pad - 4 * gap) / 4
    )
    btn_w = full_h
    x1 = P["left"] + (P["right"] - P["left"] - btn_w) / 2
    y = P["top"] - scale(HEADER_H) - pad

    for name, text, height in (
        ("TOOLBAR", "Toolbar", full_h / 2),
        ("NPANEL", "Sidebar", full_h / 2),
        ("PREV", "Previous", full_h),
        ("NEXT", "Next", full_h),
        ("PLAY", "Play", full_h),
    ):
        y2, y1 = y, y - height
        rect(s, x1, y1, x1 + btn_w, y2, (.68, .71, .74, 1))
        outline(s, x1, y1, x1 + btn_w, y2, (.35, .37, .39, 1))
        blf.size(0, scale(9))
        tw, th = blf.dimensions(0, text)
        label(x1 + (btn_w - tw) / 2, y1 + (height - th) / 2,
              text, 9)
        y = y1 - gap

    g = P["grip"]
    line(s, P["right"] - g * .7, P["top"] - scale(2),
         P["right"] - scale(2), P["top"] - g * .7, (.9, .91, .92, 1))
    line(s, P["right"] - g * .48, P["top"] - scale(2),
         P["right"] - scale(2), P["top"] - g * .48, (.9, .91, .92, 1))


class ANIM_OT_gp_xsheet(bpy.types.Operator):
    bl_idname="anim.gp_xsheet"
    bl_label="Toggle Grease Pencil Xsheet"

    def invoke(self,context,event):
        global _handler,_running,_modal_instance,_frame_offset,_layer_offset
        if _running:
            if _modal_instance: _modal_instance.finish(context)
            return {"CANCELLED"}
        if not gp_object(context):
            self.report({"WARNING"},"Select a Grease Pencil object first")
            return {"CANCELLED"}
        _frame_offset,_layer_offset=context.scene.frame_start,0
        self._timer=context.window_manager.event_timer_add(.1,window=context.window)
        _handler=bpy.types.SpaceView3D.draw_handler_add(draw_xsheet,(),"WINDOW","POST_PIXEL")
        _modal_instance,_running=self,True
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def finish(self,context):
        global _handler,_running,_modal_instance
        if getattr(self,"_timer",None):
            context.window_manager.event_timer_remove(self._timer); self._timer=None
        if _handler:
            bpy.types.SpaceView3D.draw_handler_remove(_handler,"WINDOW"); _handler=None
        _running,_modal_instance=False,None
        for area in context.window.screen.areas:
            if area.type=="VIEW_3D": area.tag_redraw()

    def modal(self,context,event):
        global _frame_offset, _layer_offset, _panel_w, _panel_h
        global _slider_text, _jump_w, _jump_h

        global _frame_offset,_layer_offset,_panel_w,_panel_h,_slider_text
        if event.type in {"ESC","RIGHTMOUSE"}:
            if getattr(self,"_slider_edit",False):
                self._slider_edit,_slider_text=False,""
                return {"RUNNING_MODAL"}
            self.finish(context)
            return {"CANCELLED"}
        if event.type=="TIMER":
            for area in context.window.screen.areas:
                if area.type=="VIEW_3D": area.tag_redraw()
            return {"PASS_THROUGH"}

        obj,area,region=gp_object(context),context.area,context.region
        if (not obj or not area or area.type!="VIEW_3D"
                or not region or region.type!="WINDOW"):
            return {"PASS_THROUGH"}

        layers,scene=list(obj.data.layers),context.scene
        L=layout(region,len(layers),scene)
        x,y=event.mouse_region_x,event.mouse_region_y

        if getattr(self,"_slider_edit",False):
            if event.value=="PRESS":
                if event.type in {"RET","NUMPAD_ENTER"}:
                    try: set_width(_slider_text)
                    except ValueError: pass
                    self._slider_edit,_slider_text=False,""
                elif event.type=="BACK_SPACE": _slider_text=_slider_text[:-1]
                else:
                    ch=getattr(event,"ascii","")
                    if ch and (ch.isdigit() or ch in ".,"):
                        _slider_text+="." if ch=="," else ch
                area.tag_redraw()
            return {"RUNNING_MODAL"}

        if event.type=="MOUSEMOVE":
            if getattr(self,"_width_drag",False): width_from_x(L,x)
            elif getattr(self,"_resize",None):
                sx,sy,sw,sh=self._resize
                _panel_w=max(1,sw+(x-sx)/scale(1))
                _panel_h=max(150,sh+(y-sy)/scale(1))
                
            elif getattr(self, "_jump_resize", None):
                sx, sy, sw, sh = self._jump_resize
                _jump_w = max(90, sw + (x - sx) / scale(1))
                _jump_h = max(140, sh + (y - sy) / scale(1))

            elif getattr(self,"_vscroll",None):
                sy,start=self._vscroll
                total=max(1,scene.frame_end-scene.frame_start+1)
                track=max(1,L["rt"]-L["rb"])
                size=max(scale(18),track*min(1,L["vr"]/total))
                travel,maximum=max(1,track-size),max(0,total-L["vr"])
                _frame_offset=clamp(round(start+(sy-y)*maximum/travel),
                                    scene.frame_start,L["mf"])
            elif getattr(self,"_hscroll",None):
                sx,start=self._hscroll
                track,maximum=max(1,L["dr"]-L["dl"]),L["mo"]
                size=max(scale(18),track*min(1,L["vc"]/max(1,len(layers))))
                _layer_offset=clamp(round(start+(x-sx)*maximum/max(1,track-size)),0,maximum)
            elif getattr(self,"_key_drag",None):
                layer,key,start=self._key_drag
                self._key_drag_target=clamp(
                    start+round((self._key_drag_start_y-y)/L["rh"]),
                    scene.frame_start,scene.frame_end)
            elif getattr(self,"_scrub",False):
                f=_frame_offset+int((L["rt"]-y)//L["rh"])
                scene.frame_set(clamp(f,scene.frame_start,scene.frame_end))
            area.tag_redraw()
            dragging=(getattr(self,"_width_drag",False) or getattr(self,"_resize",None)
                      or getattr(self,"_vscroll",None) or getattr(self,"_hscroll",None)
                      or getattr(self,"_key_drag",None) or getattr(self,"_scrub",False)
                      or getattr(self, "_jump_resize", None))
            return {"RUNNING_MODAL"} if dragging else {"PASS_THROUGH"}

        if event.type in {"WHEELUPMOUSE","WHEELDOWNMOUSE"}:
            if L["left"]<=x<=L["right"] and L["bottom"]<=y<=L["top"]:
                _frame_offset=clamp(_frame_offset+(-3 if event.type=="WHEELUPMOUSE" else 3),
                                    scene.frame_start,L["mf"])
                area.tag_redraw()
                return {"RUNNING_MODAL"}
            return {"PASS_THROUGH"}

        if event.type=="LEFTMOUSE" and event.value in {"PRESS","DOUBLE_CLICK"}:
            sb=L["top"]-scale(SLIDER_H); sx1,sx2=slider_bounds(L)
            
            if sb<=y<=L["top"] and sx1-scale(8)<=x<=sx2+scale(5):
                self._width_drag=True; width_from_x(L,x)
                return {"RUNNING_MODAL"}

            grip=scale(14)
            if L["right"]-grip<=x<=L["right"] and L["top"]-grip<=y<=L["top"]:
                self._resize=(x,y,_panel_w,_panel_h)
                return {"RUNNING_MODAL"}

            P=jump_panel(region)
            jgrip=P["grip"]
            if (P["right"]-jgrip<=x<=P["right"]
                    and P["top"]-jgrip<=y<=P["top"]):
                self._jump_resize=(x,y,_jump_w,_jump_h)
                return {"RUNNING_MODAL"}

            pad, gap = scale(8), scale(6)
            full_h = min(
                P["right"]-P["left"]-2*pad,
                (P["top"]-P["bottom"]-scale(HEADER_H)
                 -2*pad-4*gap)/4
            )
            btn_w = full_h
            bx1 = P["left"]+(P["right"]-P["left"]-btn_w)/2
            y_top = P["top"]-scale(HEADER_H)-pad

            for action, height in (
                    ("TOOLBAR", full_h/2),
                    ("NPANEL", full_h/2),
                    ("PREV", full_h),
                    ("NEXT", full_h),
                    ("PLAY", full_h)):
                y_bottom = y_top-height
                if (bx1<=x<=bx1+btn_w
                        and y_bottom<=y<=y_top):
                    if action=="TOOLBAR":
                        bpy.ops.wm.context_toggle(
                            data_path="space_data.show_region_toolbar")
                    elif action=="NPANEL":
                        bpy.ops.wm.context_toggle(
                            data_path="space_data.show_region_ui")
                    elif action=="PREV":
                        bpy.ops.screen.cycle_gp_keyframe_jump(next=False)
                    elif action=="NEXT":
                        bpy.ops.screen.cycle_gp_keyframe_jump(next=True)
                    else:
                        bpy.ops.screen.animation_play()
                    area.tag_redraw()
                    return {"RUNNING_MODAL"}
                y_top = y_bottom-gap


            if L["dr"]<=x<=L["right"] and L["rb"]<=y<=L["rt"]:
                total=max(1,scene.frame_end-scene.frame_start+1)
                off=clamp(_frame_offset-scene.frame_start,0,max(0,total-L["vr"]))
                a,b=thumb(L["rb"],L["rt"],L["vr"],total,off,reverse=True)
                if not a<=y<=b:
                    track=max(1,L["rt"]-L["rb"])
                    size=max(scale(18),track*min(1,L["vr"]/total))
                    travel=max(1,track-size)
                    ratio=clamp((L["rt"]-y-size/2)/travel,0,1)
                    _frame_offset=scene.frame_start+round(ratio*max(0,total-L["vr"]))
                self._vscroll=(y,_frame_offset)
                return {"RUNNING_MODAL"}
            if L["dl"]<=x<=L["dr"] and L["bottom"]<=y<=L["bottom"]+L["bar"]:
                self._hscroll=(x,_layer_offset)
                return {"RUNNING_MODAL"}

            frame = _frame_offset + int((L["rt"] - y) // L["rh"])

            for name, (x1, y1, x2, y2) in buttons(L["left"], L["tb"]).items():
                if x1 <= x <= x2 and y1 <= y <= y2:
                    layer = obj.data.layers.active
                    frame = scene.frame_current

                    if name == "Add Key" and layer:
                        if not any(k.frame_number == frame for k in layer.frames):
                            layer.frames.new(frame)

                    elif name == "Remove Key" and layer:
                        key = next(
                            (k for k in layer.frames if k.frame_number == frame),
                            None,
                        )
                        if key:
                            layer.frames.remove(key.frame_number)

                    elif name == "Add Layer":
                        bpy.ops.grease_pencil.layer_add()

                    elif name == "Remove Layer" and layer:
                        bpy.ops.grease_pencil.layer_remove()
                        
                    elif name == "Layer Down":
                        bpy.ops.grease_pencil.layer_move(direction='DOWN')

                    elif name == "Layer Up" and layer:
                        bpy.ops.grease_pencil.layer_move(direction='UP')
                        
                    elif name in {"Set KEY", "Set EXTREME"} and layer:
                        key = next(
                            (k for k in layer.frames if k.frame_number == frame),
                            None,
                        )
                        if key:
                            key.keyframe_type = (
                                "KEYFRAME" if name == "Set KEY" else "EXTREME"
                            )

                    elif name == "Set Start":
                        scene.frame_start = frame
                        _frame_offset = frame

                    elif name == "Set End":
                        scene.frame_end = frame

                    area.tag_redraw()
                    return {"RUNNING_MODAL"}

            if (L["left"]<=x<=L["dr"] and L["rb"]<=y<=L["rt"]
                    and scene.frame_start<=frame<=scene.frame_end):
                scene.frame_set(frame)
                if x>=L["dl"]:
                    col=int((x-L["dl"])//L["cw"]); idx=_layer_offset+col
                    if 0<=idx<len(layers):
                        layer=layers[idx]; obj.data.layers.active=layer
                        fs=sorted(layer.frames,key=lambda k:k.frame_number)
                        key=next((fs[i] for i in range(len(fs))
                                  if fs[i].frame_number<=frame<
                                  (fs[i+1].frame_number if i+1<len(fs)
                                   else scene.frame_end+1)),None)
                        if key and _frame_offset <= key.frame_number < _frame_offset + L["vr"]:
                            self._key_drag = (layer, key, key.frame_number)
                            self._key_drag_start_y = y
                            self._key_drag_target = key.frame_number
                            return {"RUNNING_MODAL"}

                self._scrub=True
                return {"RUNNING_MODAL"}

        if event.type=="LEFTMOUSE" and event.value=="RELEASE":
            if getattr(self,"_key_drag",None):
                layer,key,start=self._key_drag
                target=getattr(self,"_key_drag_target",start)
                if target!=start and not any(k.frame_number==target for k in layer.frames):
                    layer.frames.move(key.frame_number,target)
                self._key_drag=None
            self._scrub=False
            self._resize=self._vscroll=self._hscroll=None
            self._jump_resize=None
            self._width_drag=False
            area.tag_redraw()
            return {"PASS_THROUGH"}

        return {"PASS_THROUGH"}


def draw_gp_xsheet_button(self,context):
    self.layout.operator("anim.gp_xsheet",
                         text="Hide Xsheet" if _running else "Show Xsheet")


def register():
    bpy.utils.register_class(ANIM_OT_gp_xsheet)
    bpy.types.VIEW3D_HT_tool_header.prepend(draw_gp_xsheet_button)


def unregister():
    global _handler,_running,_modal_instance
    bpy.types.VIEW3D_HT_tool_header.remove(draw_gp_xsheet_button)
    if _modal_instance: _modal_instance.finish(bpy.context)
    elif _handler:
        bpy.types.SpaceView3D.draw_handler_remove(_handler,"WINDOW")
        _handler=None
    _running=False
    bpy.utils.unregister_class(ANIM_OT_gp_xsheet)


if __name__=="__main__":
    register()

