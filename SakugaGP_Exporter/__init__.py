bl_info = {
    "name" : "SakugaGP - Exporter",
    "author" : "Sadewoo (Spikysaurus)", 
    "description" : "Exporter",
    "blender" : (5, 3, 0),
    "version" : (0, 2, 2),
    "location" : "",
    "warning" : "",
    "doc_url": "https://spikysaurus.github.io/", 
    "tracker_url": "", 
    "category" : "Animation" 
}

import bpy, json, os, uuid
from bpy.app.handlers import persistent
import bpy.utils.previews

#For ORA export
import tempfile, shutil, zipfile
import xml.etree.ElementTree as ET

class Main_Layout(bpy.types.Panel):
    bl_label = ""
    bl_idname = "Main_Layout"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "SakugaGP"
    
    def draw_header(self, context):
        layout = self.layout
        layout.popover('wm.main_popover', text='Exporter', icon="TOOL_SETTINGS")
    
    def draw(self, context):
        layout = self.layout
        scene = context.scene

        header, body = layout.panel("sna_exporter_format", default_closed=False)
        header.label(text="Format")

        if body:
            col = body.column(align=True)
            row = col.row(align=True)

            for operator, label in (
                ("wm.set_to_mp4", "MP4"),
                ("wm.set_to_mov", "MOV"),
                ("wm.set_to_jpg", "JPG"),
                ("wm.set_to_png", "PNG"),
                ("wm.set_to_tga", "TGA"),
            ):
                row.operator(operator, text=label)

            col.prop(
                scene.render,
                "film_transparent",
                text="Transparent",
                icon="TEXTURE",
                toggle=True,
            )
            row = col.row(align=True)
            row.label(text="Antialiasing :")

            buttons = row.row(align=True)
            buttons.scale_x = 0.7
            buttons.operator("wm.antialiasing_enable", text="ON")
            buttons.operator("wm.antialiasing_disable", text="OFF")

        header, body = layout.panel("sna_exporter_keyframes", default_closed=False)
        header.label(text="Render Keyframes")
        if body:
            inner = body.column(align=True)
            inner.label(text="File naming :")
            inner.prop(scene, "sna_frame_number_filenames", text="")

            inner = body.column(align=True)
            inner.label(text="Targets :")
            inner.prop(scene, "sna_type_target_layer_data", text="",
                       icon="OUTLINER_DATA_GP_LAYER")
            inner.prop(scene, "sna_type_which_gp_to_renderexport", text="",
                       icon="OUTLINER_DATA_GREASEPENCIL")
                              
            inner.label(text="Skip Keyframe Types: ")
            row = inner.row(align=True)
            row.prop(scene, "sna_skip_keyframe_type",
                     text="", icon="KEYTYPE_KEYFRAME_VEC", toggle=True)
            row.prop(scene, "sna_skip_breakdown_type",
                     text="", icon="KEYTYPE_BREAKDOWN_VEC", toggle=True)
            row.prop(scene, "sna_skip_moving_hold_type",
                     text="", icon="KEYTYPE_MOVING_HOLD_VEC", toggle=True)
            row.prop(scene, "sna_skip_extreme_type",
                     text="", icon="KEYTYPE_EXTREME_VEC", toggle=True)
            row.prop(scene, "sna_skip_jitter_type",
                     text="", icon="KEYTYPE_JITTER_VEC", toggle=True)
            row.prop(scene, "sna_skip_generated_type",
                     text="", icon="KEYTYPE_GENERATED_VEC", toggle=True)

            inner.label(text="Render Layer's Keys of:")
            inner.operator("wm.render_keyframes_all",
                           text="Target", icon="RENDERLAYERS")
            inner.operator("wm.render_keyframes_current",
                           text="Current", icon="RENDERLAYERS")

        header, body = layout.panel("sna_exporter_timesheet", default_closed=False)
        header.label(text="Export Timesheet")

        if body:
            inner = body.column(align=True)

            row = inner.row(align=True)
            row.operator("wm.export_xdts", text="XDTS", icon="SPREADSHEET")
            row.operator("wm.export_xdts_info", text="", icon="INFO")

            row = inner.row(align=True)
            row.operator("wm.autosheet", text="AutoSheet Cmd", icon="DUPLICATE")
            row.operator("wm.autosheet_info", text="", icon="INFO")

        header, body = layout.panel("sna_exporter_file", default_closed=False)
        header.label(text="Export as File")
        if body:
            inner = body.column(align=True)
            inner.operator("wm.export_ora", text="ORA (Drawpile)",icon="WORLD")

class Main_Popover(bpy.types.Panel):
    bl_label = "popover"
    bl_idname = "wm.main_popover"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'WINDOW'

    def draw(self, context):
        layout = self.layout
        col = layout.column(align=True)
        layout.operator("wm.open_export_folder",text="Open Export Path", icon="FILE_FOLDER",)


class Open_Export_Folder(bpy.types.Operator):
    bl_idname = "wm.open_export_folder"
    bl_label = "Open Export Folder"
    bl_description = "Open the export folder"

    def execute(self, context):
        export_dir = os.path.join(bpy.path.abspath("//"), "export")
        os.makedirs(export_dir, exist_ok=True)
        bpy.ops.wm.path_open(filepath=export_dir)
        return {"FINISHED"}

class Export_autosheet(bpy.types.Operator):
    """Copy GP layer 'data' frames as text commands for auto-sheet."""
    bl_idname = "wm.autosheet"
    bl_label = "Copy GP Layer Data"

    def execute(self, context):
        output_lines = []
        object_names = context.scene.sna_type_which_gp_to_renderexport
        target_layer = context.scene.sna_type_target_layer_data

        for name in map(str.strip, object_names.split(",")):
            obj = bpy.data.objects.get(name)
            if not obj or target_layer not in obj.data.layers:
                continue

            tokens = [f"{obj.name}:"]
            previous_frame = None
            count = 0

            for frame in sorted(
                obj.data.layers[target_layer].frames,
                key=lambda f: f.frame_number,
            ):
                number = frame.frame_number

                if previous_frame is not None:
                    tokens.extend(["n"] * (number - previous_frame - 1))

                token = {
                    "BREAKDOWN": "dot",
                    "EXTREME": "x",
                    "MOVING_HOLD": "_",
                    "GENERATED": "rep",
                }.get(frame.keyframe_type)

                if frame.keyframe_type == "KEYFRAME":
                    count += 1
                    token = str(count)

                if token:
                    tokens.append(token)

                previous_frame = number

            output_lines.append(" ".join(tokens))

        textblock = bpy.data.texts.get("GP_Layer_Data")
        if textblock is None:
            textblock = bpy.data.texts.new("GP_Layer_Data")

        textblock.clear()
        textblock.write("".join(line + "\n" for line in output_lines))
        context.window_manager.clipboard = "\n".join(output_lines)

        self.report({'INFO'}, "Frame data copied to Text Editor and clipboard")
        return {'FINISHED'}

class Export_autosheet_info(bpy.types.Operator):
    bl_idname = "wm.autosheet_info"
    bl_label = "Auto-Sheet Information"

    def invoke(self, context, event):
        return context.window_manager.invoke_popup(self, width=260)

    def draw(self, context):
        layout = self.layout
        layout.operator("wm.url_open", text="Open auto-sheet website", icon="URL").url = "https://moaang.github.io/auto-sheet/"
        
    def execute(self, context):
        return {"FINISHED"}
    
class Render_Set_To_Mp4(bpy.types.Operator):
    bl_idname = "wm.set_to_mp4"
    bl_label = "Set to MP4"
    bl_description = "Set output setting to MP4"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        sc = bpy.context.scene
        sc.render.image_settings.media_type = "VIDEO"
        sc.render.ffmpeg.format = "MPEG4"
        sc.render.ffmpeg.codec = "H264"
        sc.render.ffmpeg.audio_codec = "AAC"
        if sc.render.film_transparent == True:
            sc.render.film_transparent = False
        return {"FINISHED"}

    def invoke(self, context, event):
        return self.execute(context)


class Render_Set_To_Mov(bpy.types.Operator):
    bl_idname = "wm.set_to_mov"
    bl_label = "Set to MOV"
    bl_description = "Set output setting to MOV (RGBA)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        sc = bpy.context.scene
        sc.render.image_settings.media_type = "VIDEO"
        sc.render.ffmpeg.format = "QUICKTIME"
        sc.render.ffmpeg.codec = "QTRLE"
        if sc.render.film_transparent == True:
            sc.render.image_settings.color_mode = "RGBA"
        else :
            sc.render.film_transparent = True
            sc.render.image_settings.color_mode = "RGBA"
        sc.render.ffmpeg.audio_codec = "AAC"
        return {"FINISHED"}

    def invoke(self, context, event):
        return self.execute(context)


class Render_Set_To_Png(bpy.types.Operator):
    bl_idname = "wm.set_to_png"
    bl_label = "Set to PNG"
    bl_description = "Set output setting to PNG"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        sc = bpy.context.scene
        sc.render.image_settings.media_type = "IMAGE"
        sc.render.image_settings.file_format = "PNG"
        if sc.render.film_transparent == True:
            sc.render.image_settings.color_mode = "RGBA"
        else :
            sc.render.image_settings.color_mode = "RGBA"
            sc.render.film_transparent = True
        return {"FINISHED"}

    def invoke(self, context, event):
        return self.execute(context)

class Render_Set_To_Tga(bpy.types.Operator):
    bl_idname = "wm.set_to_tga"
    bl_label = "Set to TGA"
    bl_description = "Set output setting to TGA"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        sc = bpy.context.scene
        sc.render.image_settings.media_type = "IMAGE"
        sc.render.image_settings.file_format = "TARGA"
        if sc.render.film_transparent == True:
            sc.render.image_settings.color_mode = "RGBA"
        else :
            sc.render.image_settings.color_mode = "RGBA"
            sc.render.film_transparent = True
        return {"FINISHED"}

    def invoke(self, context, event):
        return self.execute(context)
    
class Render_Set_To_Jpg(bpy.types.Operator):
    bl_idname = "wm.set_to_jpg"
    bl_label = "Set to JPG"
    bl_description = "Set output setting to JPG"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        sc = bpy.context.scene
        sc.render.image_settings.media_type = "IMAGE"
        sc.render.image_settings.file_format = "JPEG"
        if sc.render.film_transparent == True:
            sc.render.image_settings.color_mode = "RGB"
            sc.render.film_transparent = False
        return {"FINISHED"}

    def invoke(self, context, event):
        return self.execute(context)
    
class Render_Keyframes_current(bpy.types.Operator):
    bl_idname = "wm.render_keyframes_current"
    bl_label = "Render Layer Keyframes (Default)"
    bl_description = (
        "Render the active layer's keyframes without hiding other objects"
    )
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scene = context.scene
        obj = context.object

        if not obj or obj.type != "GREASEPENCIL":
            self.report({"ERROR"}, "Select a Grease Pencil object!")
            return {"CANCELLED"}

        naming = scene.sna_frame_number_filenames

        skip_types = {
            keyframe_type
            for keyframe_type, prop_name in {
                "KEYFRAME": "sna_skip_keyframe_type",
                "BREAKDOWN": "sna_skip_breakdown_type",
                "MOVING_HOLD": "sna_skip_moving_hold_type",
                "EXTREME": "sna_skip_extreme_type",
                "JITTER": "sna_skip_jitter_type",
                "GENERATED": "sna_skip_generated_type",
            }.items()
            if getattr(scene, prop_name, False)
        }

        layer = obj.data.layers.active
        if not layer:
            self.report({"ERROR"}, "The Grease Pencil object has no active layer!")
            return {"CANCELLED"}

        frames = sorted(
            (
                frame
                for frame in layer.frames
                if frame.keyframe_type not in skip_types
            ),
            key=lambda frame: frame.frame_number,
        )

        if not frames:
            self.report({"WARNING"}, "No keyframes match the current skip settings.")
            return {"CANCELLED"}

        export_dir = os.path.join(
            bpy.path.abspath("//"),
            "export",
            obj.name,
        )
        os.makedirs(export_dir, exist_ok=True)

        scene.render.image_settings.media_type = "IMAGE"
        scene.render.image_settings.color_mode = (
            "RGBA" if scene.render.film_transparent else "RGB"
        )

        original_filepath = scene.render.filepath

        try:
            for index, frame in enumerate(frames, start=1):
                frame_number = frame.frame_number
                scene.frame_set(frame_number)

                if naming == "Counting Numbers":
                    filename = str(index)
                elif naming == "GP name + Counting Numbers":
                    filename = f"{obj.name}_{str(index).zfill(4)}"
                elif naming == "Frame Numbers":
                    filename = str(frame_number)
                elif naming == "GP name + Frame Numbers":
                    filename = f"{obj.name}_{str(frame_number).zfill(4)}"
                else:
                    filename = f"{obj.name}_{str(frame_number).zfill(4)}"

                scene.render.filepath = os.path.join(export_dir, filename)
                bpy.ops.render.render(write_still=True)
        finally:
            scene.render.filepath = original_filepath

        return {"FINISHED"}

    def invoke(self, context, event):
        return self.execute(context)


class Render_Keyframes_all(bpy.types.Operator):
    bl_idname = "wm.render_keyframes_all"
    bl_label = "Render All Keyframes"
    bl_description = (
        "Render keyframe data from the target layer in the selected Grease Pencil "
        "objects, hiding other listed objects during rendering"
    )
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scene = context.scene
        filename_mode = scene.sna_frame_number_filenames

        skip_types = {
            keyframe_type
            for keyframe_type, prop_name in {
                "KEYFRAME": "sna_skip_keyframe_type",
                "BREAKDOWN": "sna_skip_breakdown_type",
                "MOVING_HOLD": "sna_skip_moving_hold_type",
                "EXTREME": "sna_skip_extreme_type",
                "JITTER": "sna_skip_jitter_type",
                "GENERATED": "sna_skip_generated_type",
            }.items()
            if getattr(scene, prop_name, False)
        }

        layers = [
            name.strip()
            for name in scene.sna_type_which_gp_to_renderexport.split(",")
            if name.strip()
        ]
        target_layer = scene.sna_type_target_layer_data

        export_dir = os.path.join(bpy.path.abspath("//"), "export")
        os.makedirs(export_dir, exist_ok=True)

        use_gp_name = filename_mode.startswith("GP name +")
        use_count = filename_mode.endswith("Counting Numbers")

        for layer_name in layers:
            # Hide other listed objects while rendering this object.
            for name in layers:
                obj_to_hide = bpy.data.objects.get(name)
                if obj_to_hide:
                    obj_to_hide.hide_render = (name != layer_name)

            obj = bpy.data.objects.get(layer_name)
            if not obj or obj.type != "GREASEPENCIL":
                continue

            layer_dir = os.path.join(export_dir, layer_name)
            os.makedirs(layer_dir, exist_ok=True)

            gp_layer = obj.data.layers.get(target_layer)
            if not gp_layer:
                continue

            frames = [
                frame.frame_number
                for frame in gp_layer.frames
                if frame.keyframe_type not in skip_types
            ]

            count = 0
            for frame_nr in frames:
                scene.frame_set(frame_nr)
                count += 1

                if use_count:
                    number = str(count).zfill(4) if use_gp_name else str(count)
                else:
                    number = str(frame_nr).zfill(4) if use_gp_name else str(frame_nr)

                prefix = f"{layer_name}_" if use_gp_name else ""
                scene.render.filepath = os.path.join(
                    layer_dir,
                    prefix + number,
                )
                bpy.ops.render.render(write_still=True)

        return {"FINISHED"}

    def invoke(self, context, event):
        return self.execute(context)


class Export_xdts(bpy.types.Operator):
    bl_idname = "wm.export_xdts"
    bl_label = "Export XDTS"
    bl_description = "Export Grease Pencils Data's first layer keyframes to XDTS"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):

        scene = context.scene
        names = scene.sna_type_which_gp_to_renderexport.split(",")
        target_layer = scene.sna_type_target_layer_data
        end = scene.frame_end

        symbols = {
            "BREAKDOWN": "SYMBOL_TICK_1",
            "JITTER": "SYMBOL_TICK_2",
            "MOVING_HOLD": "SYMBOL_HYPHEN",
            "EXTREME": "SYMBOL_NULL_CELL",
        }
        tracks = []

        for track_no, name in enumerate(names):
            gp = bpy.data.grease_pencils.get(name)
            layer = gp.layers.get(target_layer) if gp else None
            if not layer:
                continue

            frames, count = [], 0
            for frame in layer.frames:
                if frame.keyframe_type == "KEYFRAME":
                    count += 1
                    value = str(count)
                else:
                    value = symbols.get(frame.keyframe_type)
                    if value is None:
                        continue

                frames.append({
                    "data": [{"id": 0, "values": [value]}],
                    "frame": int(frame.frame_number) - 1,
                })

            frames.append({
                "data": [{"id": 0, "values": ["SYMBOL_NULL_CELL"]}],
                "frame": end,
            })
            tracks.append({"trackNo": track_no, "frames": frames})

        data = {
            "header": {"cut": 0, "scene": 0},
            "timeTables": [{
                "duration": end,
                "fields": [{"fieldId": 0, "tracks": tracks}],
                "name": "",
                "timeTableHeaders": [{"fieldId": 0, "names": names}],
            }],
            "version": 5,
        }

        export_dir = bpy.path.abspath("//export")
        os.makedirs(export_dir, exist_ok=True)
        filepath = os.path.join(export_dir, "Timesheet.xdts")

        with open(filepath, "w") as file:
            file.write("exchangeDigitalTimeSheet Save Data" + json.dumps(data))

        return {"FINISHED"}

    def invoke(self, context, event):
        return self.execute(context)

class Export_xdts_info(bpy.types.Operator):
    bl_idname = "wm.export_xdts_info"
    bl_label = "XDTS Information"

    def invoke(self, context, event):
        return context.window_manager.invoke_popup(self, width=260)

    def draw(self, context):
        layout = self.layout
        layout.label(text="BREAKDOWN : SYMBOL_TICK_1")
        layout.label(text="JITTER : SYMBOL_TICK_2")
        layout.label(text="MOVING_HOLD : SYMBOL_HYPHEN")
        layout.label(text="EXTREME : SYMBOL_NULL_CELL")

    def execute(self, context):
        return {"FINISHED"}

class Export_ora(bpy.types.Operator):
    bl_idname = "wm.export_ora"
    bl_label = "Export Keyframes as Drawpile ORA"
    bl_description = "Export selected Grease Pencil keyframes to Drawpile ORA"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scene, render = context.scene, context.scene.render
        out_dir = bpy.path.abspath("//export")
        os.makedirs(out_dir, exist_ok=True)

        names = [n.strip() for n in scene.sna_type_which_gp_to_renderexport.split(",") if n.strip()]
        target, skip_extreme = scene.sna_type_target_layer_data, scene.sna_skip_extreme_type
        selected = []

        for name in names:
            obj = bpy.data.objects.get(name)
            layer = obj.data.layers.get(target) if obj and obj.type == "GREASEPENCIL" else None
            if layer:
                frames = sorted({
                    int(f.frame_number) for f in layer.frames
                    if not (skip_extreme and f.keyframe_type == "EXTREME")
                })
                if frames:
                    selected.append((obj.name, obj, frames))

        if not selected:
            self.report({"WARNING"}, "No matching Grease Pencil keyframes")
            return {"CANCELLED"}

        saved = (
            scene.frame_current, render.filepath,
            render.image_settings.file_format, render.image_settings.color_mode,
            {o: o.hide_render for o in bpy.data.objects},
        )
        temp = tempfile.mkdtemp(prefix="ora_", dir=out_dir)
        dp = "http://drawpile.net/"
        ET.register_namespace("drawpile", dp)

        try:
            render.image_settings.file_format = "PNG"
            render.image_settings.color_mode = "RGBA"
            rendered, render_no = [], 0

            for name, obj, frames in selected:
                for other in bpy.data.objects:
                    if other.type == "GREASEPENCIL":
                        other.hide_render = other != obj

                entries = []
                for frame in frames:
                    scene.frame_set(frame)
                    render_no += 1
                    path = os.path.join(temp, f"render_{render_no:04d}.png")
                    render.filepath = path
                    bpy.ops.render.render(write_still=True)

                    if not os.path.isfile(path) and os.path.isfile(path + ".png"):
                        path += ".png"
                    if not os.path.isfile(path):
                        raise RuntimeError(f"PNG was not created: {path}")
                    entries.append({"frame": frame, "path": path})

                rendered.append((name, entries))

            width = render.resolution_x * render.resolution_percentage // 100
            height = render.resolution_y * render.resolution_percentage // 100
            root = ET.Element(
                "image", w=str(width), h=str(height), version="0.0.6",
                xres="72", yres="72",
            )
            root.set(f"{{{dp}}}framerate", "24")
            root.set(f"{{{dp}}}framefrac", "0")
            stack = ET.SubElement(root, "stack")

            folders = {}
            for name, entries in reversed(rendered):
                folder = ET.SubElement(
                    stack, "stack", opacity="1.0000",
                    name=name, isolation="isolate",
                )
                folders[name] = folder

                for number, entry in enumerate(entries, start=1):
                    key_group = ET.SubElement(
                        folder, "stack", opacity="1.0000",
                        name=f"Key {number}", isolation="isolate",
                    )
                    entry["layer_element"] = ET.SubElement(
                        key_group, "layer", src="", opacity="1.0000", name="Line",
                    )

            # Count each Key group, Line layer, and outer object folder.
            # Track references point to the Line layer within each Key group.
            indices, index = {}, 0
            for name, entries in reversed(rendered):
                for entry in entries:
                    index += 1  # Key group
                    indices[id(entry)] = index
                    entry["src"] = f"data/layer-{index:04d}.png"
                    index += 1  # Line layer
                index += 1  # Outer object folder

            for _, entries in rendered:
                for entry in entries:
                    entry["layer_element"].set("src", entry["src"])

            last = max(entry["frame"] for _, entries in rendered for entry in entries)
            timeline = ET.SubElement(
                root, f"{{{dp}}}timeline",
                frames=str(max(124, last)),
                first="0",
                last=str(max(0, last - 1)),
            )

            for name, entries in rendered:
                track = ET.SubElement(timeline, f"{{{dp}}}track", name=name)
                for entry in entries:
                    ET.SubElement(
                        track, f"{{{dp}}}keyframe",
                        frame=str(entry["frame"] - 1),
                        layer=str(indices[id(entry)]),
                    )

            all_entries = [entry for _, entries in rendered for entry in entries]
            filepath = os.path.join(out_dir, "animation.ora")
            with zipfile.ZipFile(filepath, "w", zipfile.ZIP_DEFLATED) as z:
                z.writestr(
                    "mimetype", "image/openraster",
                    compress_type=zipfile.ZIP_STORED,
                )
                for entry in all_entries:
                    z.write(entry["path"], entry["src"])
                z.write(all_entries[0]["path"], "mergedimage.png")
                z.write(all_entries[0]["path"], "Thumbnails/thumbnail.png")
                z.writestr(
                    "stack.xml",
                    ET.tostring(root, encoding="utf-8", xml_declaration=True),
                )

        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}

        finally:
            frame, old_path, fmt, mode, hidden = saved
            scene.frame_set(frame)
            render.filepath = old_path
            render.image_settings.file_format = fmt
            render.image_settings.color_mode = mode
            for obj, value in hidden.items():
                obj.hide_render = value
            shutil.rmtree(temp, ignore_errors=True)

        self.report({"INFO"}, f"Exported {filepath}")
        return {"FINISHED"}

    def invoke(self, context, event):
        return self.execute(context)
    
class Antialiasing_enable(bpy.types.Operator):
    bl_idname = "wm.antialiasing_enable"
    bl_label = "Add Antialiasing"
    bl_description = ""
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        bpy.context.scene.grease_pencil_settings.antialias_threshold_render = 1.0
        bpy.context.scene.grease_pencil_settings.antialias_threshold = 1.0
        bpy.context.scene.render.dither_intensity = 1.0
        bpy.context.scene.grease_pencil_settings.aa_samples = 8
        return {"FINISHED"}

    def invoke(self, context, event):
        return self.execute(context)

class Antialiasing_disable(bpy.types.Operator):
    bl_idname = "wm.antialiasing_disable"
    bl_label = "Remove Antialiasing"
    bl_description = ""
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        bpy.context.scene.grease_pencil_settings.antialias_threshold_render = 0.0
        bpy.context.scene.grease_pencil_settings.antialias_threshold = 0.0
        bpy.context.scene.render.dither_intensity = 0.0
        bpy.context.scene.grease_pencil_settings.aa_samples = 1
        return {"FINISHED"}

    def invoke(self, context, event):
        return self.execute(context)

_SCENE_PROPERTIES = {
    "sna_camera_action_1_name": bpy.props.StringProperty(
        name="Camera Action 1 Name", default="CameraAction"
    ),
    "sna_camera_action_2_name": bpy.props.StringProperty(
        name="Camera Action 2 Name", default="CameraOverscan"
    ),
    "sna_toggle_overscan_as_well": bpy.props.BoolProperty(
        name="Toggle Overscan as well", default=True
    ),
    "sna_type_target_layer_data": bpy.props.StringProperty(
        name="Target Layer",
        description="Type which layer name as target to export its keyframes data",
        default="data",
    ),
    "sna_type_which_gp_to_renderexport": bpy.props.StringProperty(
        name="Target Grease Pencils",
        description="Type which Greace Pencil Data to render (GP data names 'bpy.data.grease_pencils')",
        default="A,B,C",
    ),
    "sna_frame_number_filenames": bpy.props.EnumProperty(
        name="Frame number filenames",
        items=[
            ("Counting Numbers", "Counting Numbers", "", 0, 0),
            ("GP name + Counting Numbers", "GP name + Counting Numbers", "", 0, 1),
            ("Frame Numbers", "Frame Numbers", "", 0, 2),
            ("GP name + Frame Numbers", "GP name + Frame Numbers", "", 0, 3),
        ],
    ),
    "sna_skip_keyframe_type": bpy.props.BoolProperty(name="Keyframe", default=False),
    "sna_skip_breakdown_type": bpy.props.BoolProperty(name="Breakdown", default=False),
    "sna_skip_moving_hold_type": bpy.props.BoolProperty(name="Moving Hold", default=False),
    "sna_skip_extreme_type": bpy.props.BoolProperty(name="Extreme", default=True),
    "sna_skip_jitter_type": bpy.props.BoolProperty(name="Jitter", default=False),
    "sna_skip_generated_type": bpy.props.BoolProperty(name="Generated", default=False)
}

_CLASSES = (
    Main_Layout,
    Main_Popover,
    Render_Set_To_Mp4,
    Render_Set_To_Mov,
    Render_Set_To_Png,
    Render_Set_To_Jpg,
    Render_Set_To_Tga,
    Export_ora,
    Export_xdts,
    Export_xdts_info,
    Render_Keyframes_all,
    Render_Keyframes_current,
    Antialiasing_enable,
    Antialiasing_disable,
    Export_autosheet,
    Export_autosheet_info,
    Open_Export_Folder
)

def register():
    for name, prop in _SCENE_PROPERTIES.items():
        setattr(bpy.types.Scene, name, prop)
    for cls in _CLASSES:
        bpy.utils.register_class(cls)

def unregister():
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
    for name in reversed(_SCENE_PROPERTIES):
        delattr(bpy.types.Scene, name)

if __name__ == "__main__":
    register()

