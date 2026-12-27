bl_info = {
    "name" : "SakugaGP - Custom Tools",
    "author" : "Sadewoo (Spikysaurus)", 
    "description" : "Custom Tools",
    "blender" : (5, 3, 0),
    "version" : (0, 1, 1),
    "location" : "",
    "warning" : "",
    "doc_url": "https://spikysaurus.github.io/", 
    "tracker_url": "", 
    "category" : "Animation" 
}

import bpy, json, os, sys, subprocess

button_defs = []
current_json_path = None


def asset_library_items(self, context):
    libraries = bpy.context.preferences.filepaths.asset_libraries
    items = [(lib.name, lib.name, lib.path or "") for lib in libraries if lib.path]
    return items or [("", "No asset libraries found", "")]


def get_user_library_path():
    name = getattr(bpy.context.scene, "tools_asset_library", "")
    for lib in bpy.context.preferences.filepaths.asset_libraries:
        if lib.name == name and lib.path:
            return bpy.path.abspath(lib.path)
    return None


def get_json_path():
    if current_json_path:
        return current_json_path
    lib = get_user_library_path()
    return os.path.join(os.path.dirname(lib), "CustomTools.json") if lib else None


def get_toolbar_folder():
    path = get_json_path()
    if not path:
        return None
    folder = os.path.join(os.path.dirname(path), os.path.splitext(os.path.basename(path))[0])
    os.makedirs(folder, exist_ok=True)
    return folder


def resolve_button_paths(buttons):
    folder = get_toolbar_folder()
    if folder:
        for button in buttons:
            button["script_path"] = os.path.join(
                folder, os.path.basename(button.get("script_path", ""))
            )
    return buttons


def load_button_defs(path):
    global button_defs
    if path and os.path.isfile(path):
        with open(path, "r", encoding="utf-8") as f:
            button_defs = resolve_button_paths(json.load(f))
    else:
        button_defs = []


def on_asset_library_change(self, context):
    global current_json_path
    current_json_path = None
    try:
        load_button_defs(get_json_path())
    except Exception as e:
        print(f"CustomTools: could not load selected library JSON: {e}")
    for screen in bpy.data.screens:
        for area in screen.areas:
            area.tag_redraw()


def save_buttons_to_disk():
    path = get_json_path()
    if not path:
        raise RuntimeError("No JSON path available")

    for button in button_defs:
        script_path = bpy.path.abspath(os.path.expanduser(button.get("script_path", "")))
        if not script_path:
            continue
        text = next(
            (t for t in bpy.data.texts
             if t.filepath and bpy.path.abspath(t.filepath) == script_path),
            None
        )
        if text is not None:
            os.makedirs(os.path.dirname(script_path), exist_ok=True)
            with open(script_path, "w", encoding="utf-8") as f:
                f.write(text.as_string())
        elif not os.path.isfile(script_path):
            raise FileNotFoundError(f"Script not found: {script_path}")

    data = [
        {**button, "script_path": os.path.basename(button.get("script_path", ""))}
        for button in button_defs
    ]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)
    return path


class choose_buttons_json(bpy.types.Operator):
    bl_idname = "wm.choose_buttons_json"
    bl_label = "Choose Buttons JSON"

    filepath: bpy.props.StringProperty(subtype="FILE_PATH")
    filter_glob: bpy.props.StringProperty(default="*.json", options={'HIDDEN'})

    def invoke(self, context, event):
        self.filepath = get_json_path() or ""
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        global current_json_path
        if not self.filepath:
            return {'CANCELLED'}
        current_json_path = bpy.path.abspath(self.filepath)
        try:
            load_button_defs(current_json_path)
        except Exception as e:
            self.report({'ERROR'}, f"Could not load JSON: {e}")
            return {'CANCELLED'}
        for screen in bpy.data.screens:
            for area in screen.areas:
                area.tag_redraw()
        self.report({'INFO'}, f"Using {current_json_path}")
        return {'FINISHED'}


class add_button(bpy.types.Operator):
    bl_idname = "wm.add_button"
    bl_label = "Add Custom Button"

    label: bpy.props.StringProperty(name="Button Label", default="NewButton")
    script: bpy.props.StringProperty(name="Python Script", default="print('Hello World!')")

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        folder = get_toolbar_folder()
        if not folder:
            self.report({'ERROR'}, "User Library not found")
            return {'CANCELLED'}
        path = os.path.join(folder, f"{self.label.replace(' ', '_')}.py")
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(self.script)
        except Exception as e:
            self.report({'ERROR'}, f"Failed to save script: {e}")
            return {'CANCELLED'}
        button_defs.append({"label": self.label, "script_path": path})
        return {'FINISHED'}


class save_buttons(bpy.types.Operator):
    bl_idname = "wm.save_buttons"
    bl_label = "Save Buttons"

    def execute(self, context):
        try:
            path = save_buttons_to_disk()
        except Exception as e:
            self.report({'ERROR'}, f"Failed to save buttons: {e}")
            return {'CANCELLED'}
        self.report({'INFO'}, f"Saved: {path}")
        return {'FINISHED'}


class load_buttons(bpy.types.Operator):
    bl_idname = "wm.load_buttons"
    bl_label = "Load Buttons"

    def execute(self, context):
        path = get_json_path()
        if not path or not os.path.isfile(path):
            self.report({'ERROR'}, f"JSON file not found: {path}")
            return {'CANCELLED'}
        try:
            load_button_defs(path)
        except Exception as e:
            self.report({'ERROR'}, f"Failed to load JSON: {e}")
            return {'CANCELLED'}
        self.report({'INFO'}, f"Loaded {len(button_defs)} buttons")
        return {'FINISHED'}


presets = {
    "Cut": "import bpy\nbpy.ops.grease_pencil.copy()\nbpy.ops.grease_pencil.delete()",
    "Copy": "import bpy\nbpy.ops.grease_pencil.copy()",
    "Paste": "import bpy\nbpy.ops.grease_pencil.paste()",
    "Delete": "import bpy\nbpy.ops.grease_pencil.delete()",
    "👆": "import bpy\nbpy.ops.object.mode_set(mode='EDIT')\nbpy.ops.wm.tool_set_by_id(name='builtin.select_lasso')",
    "🖍": "import bpy\nbpy.ops.object.mode_set(mode='PAINT_GREASE_PENCIL')\nbpy.ops.wm.tool_set_by_id(name='builtin.brush')",
    "💊": "import bpy\nbpy.ops.object.mode_set(mode='PAINT_GREASE_PENCIL')\nbpy.ops.wm.tool_set_by_id(name='builtin_brush.Erase')",
    "🪣": "import bpy\nbpy.ops.object.mode_set(mode='PAINT_GREASE_PENCIL')\nbpy.ops.wm.tool_set_by_id(name='builtin_brush.Fill')",
    "メ": "import bpy\nbpy.ops.object.mode_set(mode='PAINT_GREASE_PENCIL')\nbpy.ops.wm.tool_set_by_id(name='builtin.trim')",
    "꠹": "import bpy\nbpy.ops.object.mode_set(mode='SCULPT_GREASE_PENCIL')",
    "╱": "import bpy\nbpy.ops.object.mode_set(mode='PAINT_GREASE_PENCIL')\nbpy.ops.wm.tool_set_by_id(name='builtin.line')",
    "🐵": "import bpy\nbpy.ops.object.mode_set(mode='OBJECT')\nbpy.ops.wm.tool_set_by_id(name='builtin.transform')",
    "▲": "import bpy\nbpy.ops.grease_pencil.reorder(direction='TOP')",
    "▼": "import bpy\nbpy.ops.grease_pencil.reorder(direction='BOTTOM')",
    "X": "import bpy\nbpy.ops.transform.mirror(orient_type='GLOBAL', constraint_axis=(True, False, False))",
    "Y": "import bpy\nbpy.ops.transform.mirror(orient_type='GLOBAL', constraint_axis=(False, False, True))",
    "💠": "import bpy\nbpy.ops.object.mode_set(mode='EDIT')\nbpy.ops.wm.tool_set_by_id(name='builtin.move')",
}


class load_preset(bpy.types.Operator):
    bl_idname = "wm.load_preset"
    bl_label = "Load Preset"

    preset: bpy.props.EnumProperty(
        name="Preset",
        items=[
            ("Cut", "Cut", ""), ("Copy", "Copy", ""), ("Paste", "Paste", ""),
            ("Delete", "Delete", ""), ("👆", "Lasso", ""), ("🖍", "Brush", ""),
            ("💊", "Eraser", ""), ("🪣", "Fill", ""), ("メ", "Trim", ""),
            ("꠹", "Sculpt", ""), ("╱", "Line", ""), ("🐵", "Transform Object", ""),
            ("▲", "Reorder Stroke to Top", ""), ("▼", "Reorder Stroke to Bottom", ""),
            ("X", "Mirror Stroke Horizontally", ""), ("Y", "Mirror Stroke Vertically", ""),
            ("💠", "Transform Stroke", ""),
        ],
    )

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        folder = get_toolbar_folder()
        if not folder:
            self.report({'ERROR'}, "No JSON path available")
            return {'CANCELLED'}
        label = self.preset.capitalize()
        path = os.path.join(folder, f"{label}.py")
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(presets[self.preset])
        except Exception as e:
            self.report({'ERROR'}, f"Failed to save preset: {e}")
            return {'CANCELLED'}
        button_defs.append({"label": label, "script_path": path})
        return {'FINISHED'}


class load_all_presets(bpy.types.Operator):
    bl_idname = "wm.load_all_presets"
    bl_label = "Load All Presets"

    def execute(self, context):
        folder = get_toolbar_folder()
        if not folder:
            self.report({'ERROR'}, "No JSON path available")
            return {'CANCELLED'}
        for label, code in presets.items():
            path = os.path.join(folder, f"{label}.py")
            try:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(code)
            except Exception as e:
                self.report({'ERROR'}, f"Failed to save {label}: {e}")
                continue
            if not any(b.get("label") == label for b in button_defs):
                button_defs.append({"label": label, "script_path": path})
        return {'FINISHED'}


class exec_button(bpy.types.Operator):
    bl_idname = "wm.exec_button"
    bl_label = "Execute Custom Button"

    script_path: bpy.props.StringProperty(subtype="FILE_PATH")

    def execute(self, context):
        path = bpy.path.abspath(os.path.expanduser(self.script_path))
        if not path or not os.path.isfile(path):
            self.report({'ERROR'}, f"Script not found: {path or '(empty path)'}")
            return {'CANCELLED'}
        try:
            with open(path, "r", encoding="utf-8") as f:
                code = f.read()
            exec(compile(code, path, "exec"), {"bpy": bpy})
        except Exception as e:
            self.report({'ERROR'}, f"Execution failed: {e}")
            return {'CANCELLED'}
        return {'FINISHED'}


class edit_button_script(bpy.types.Operator):
    bl_idname = "wm.edit_button_script"
    bl_label = "Edit Button Script"

    script_path: bpy.props.StringProperty(subtype="FILE_PATH")

    def execute(self, context):
        path = bpy.path.abspath(os.path.expanduser(self.script_path))
        if not path or not os.path.isfile(path):
            self.report({'ERROR'}, f"Script not found: {path or '(empty path)'}")
            return {'CANCELLED'}

        if context.scene.tools_use_os_text_editor:
            try:
                if sys.platform == "win32":
                    os.startfile(path)
                elif sys.platform == "darwin":
                    subprocess.Popen(["open", path])
                else:
                    subprocess.Popen(["xdg-open", path])
            except Exception as e:
                self.report({'ERROR'}, f"Could not open external editor: {e}")
                return {'CANCELLED'}
            return {'FINISHED'}

        try:
            text = next(
                (t for t in bpy.data.texts
                 if t.filepath and bpy.path.abspath(t.filepath) == path),
                None
            )
            if text is None:
                text = bpy.data.texts.load(path, internal=False)

            existing = {w.as_pointer() for w in context.window_manager.windows}
            result = bpy.ops.wm.window_new()
            if 'FINISHED' not in result:
                self.report({'ERROR'}, "Could not create a new Blender window")
                return {'CANCELLED'}

            def set_new_window_to_text_editor():
                for window in bpy.context.window_manager.windows:
                    if window.as_pointer() in existing:
                        continue
                    for area in window.screen.areas:
                        area.type = 'TEXT_EDITOR'
                        area.spaces.active.text = text
                        return None
                return 0.1

            bpy.app.timers.register(set_new_window_to_text_editor, first_interval=0.1)
        except Exception as e:
            self.report({'ERROR'}, f"Could not open script in Blender: {e}")
            return {'CANCELLED'}
        return {'FINISHED'}


class button_settings(bpy.types.Operator):
    bl_idname = "wm.button_settings"
    bl_label = "Button Settings"

    script_path: bpy.props.StringProperty(subtype="FILE_PATH")
    new_label: bpy.props.StringProperty(name="Label")
    new_script_filename: bpy.props.StringProperty(name="Script")
    delete_button: bpy.props.BoolProperty(name="Delete Button", default=False)

    def find_button(self):
        target = bpy.path.abspath(self.script_path)
        return next(
            (b for b in button_defs
             if bpy.path.abspath(b.get("script_path", "")) == target),
            None
        )

    def invoke(self, context, event):
        button = self.find_button()
        if button is None:
            self.report({'ERROR'}, "Button not found")
            return {'CANCELLED'}
        self.new_label = button.get("label", "Button")
        self.new_script_filename = os.path.basename(button.get("script_path", ""))
        self.delete_button = False
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "new_label")
        layout.prop(self, "new_script_filename")

        row = layout.row()
        op = row.operator("wm.edit_button_script", text="Edit Script", icon='TEXT')
        op.script_path = self.script_path
        row.prop(self, "delete_button", text="Delete this button?")


    def execute(self, context):
        button = self.find_button()
        if button is None:
            return {'FINISHED'}

        old_path = bpy.path.abspath(button.get("script_path", ""))

        if self.delete_button:
            button_defs.remove(button)
            try:
                if old_path and os.path.isfile(old_path):
                    os.remove(old_path)
                save_buttons_to_disk()
            except Exception as e:
                self.report({'ERROR'}, f"Button deleted, but saving failed: {e}")
                return {'CANCELLED'}
            return {'FINISHED'}

        label = self.new_label.strip()
        filename = os.path.basename(self.new_script_filename.strip())
        if not label or not filename:
            self.report({'ERROR'}, "Label and script filename cannot be empty")
            return {'CANCELLED'}
        if not filename.lower().endswith(".py"):
            filename += ".py"

        folder = get_toolbar_folder()
        if not folder:
            self.report({'ERROR'}, "No toolbar folder available")
            return {'CANCELLED'}

        new_path = os.path.abspath(os.path.join(folder, filename))
        if os.path.dirname(os.path.normcase(new_path)) != os.path.normcase(os.path.abspath(folder)):
            self.report({'ERROR'}, "Invalid script filename")
            return {'CANCELLED'}

        try:
            if new_path != old_path:
                text = next(
                    (t for t in bpy.data.texts
                     if t.filepath and bpy.path.abspath(t.filepath) == old_path),
                    None
                )
                if text is not None:
                    contents = text.as_string()
                else:
                    with open(old_path, "r", encoding="utf-8") as f:
                        contents = f.read()

                if os.path.exists(new_path):
                    self.report({'ERROR'}, "A script with that filename already exists")
                    return {'CANCELLED'}

                with open(new_path, "w", encoding="utf-8") as f:
                    f.write(contents)
                button["script_path"] = new_path
                if os.path.isfile(old_path):
                    os.remove(old_path)

            button["label"] = label
            save_buttons_to_disk()
        except Exception as e:
            self.report({'ERROR'}, f"Could not save button settings: {e}")
            return {'CANCELLED'}

        return {'FINISHED'}


class open_json_folder(bpy.types.Operator):
    bl_idname = "wm.open_json_folder"
    bl_label = "Open JSON Folder"

    def execute(self, context):
        path = get_json_path()
        if not path:
            self.report({'ERROR'}, "No JSON path available")
            return {'CANCELLED'}
        folder = os.path.dirname(path)
        try:
            if sys.platform == "win32":
                os.startfile(folder)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", folder])
            else:
                subprocess.Popen(["xdg-open", folder])
        except Exception as e:
            self.report({'ERROR'}, f"Could not open folder: {e}")
            return {'CANCELLED'}
        return {'FINISHED'}


class Tools_Popover(bpy.types.Panel):
    bl_label = "Popover"
    bl_idname = "WM_PT_tools_popover"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'WINDOW'

    def draw(self, context):
        layout = self.layout
        
        box = layout.box()
        box.label(text="Asset Library")
        box.prop(context.scene, "tools_asset_library",text="")
        
        box = layout.box()
        box.label(text="Add Button")
        col = box.column(align=True)
        col.operator("wm.add_button", text="Add New Button", icon='ADD')
        col.operator("wm.load_preset", text="Add Preset Button", icon='ADD')
        col.operator("wm.load_all_presets", text="Default Button Set", icon='ADD')

        box = layout.box()
        box.label(text="Files")
        col = box.column(align=True)
        col.operator("wm.save_buttons", text="Save JSON", icon='FILE_TICK')
        col.operator("wm.load_buttons", text="Load JSON", icon='FILE_REFRESH')
        col.operator("wm.open_json_folder", text="Open JSON Folder", icon='FILE_FOLDER')

        box = layout.box()
        box.label(text="Button Set")
        col = box.column(align=True)
        col.operator("wm.choose_buttons_json", text="Choose JSON", icon='FILEBROWSER')

        box = layout.box()
        box.label(text="Buttons Editing")
        col = box.column(align=True)
        col.prop(context.scene, "tools_buttons_edit_mode", text="Buttons edit mode")
        col.prop(context.scene, "tools_use_os_text_editor", text="Use external text editor")


class toolbar:
    @staticmethod
    def draw(self, context):
        layout = self.layout
        layout.popover("WM_PT_tools_popover", text="Tools", icon='TOOL_SETTINGS')
        resolve_button_paths(button_defs)

        if context.scene.tools_buttons_edit_mode:
            col = layout.column(align=True)
            col.scale_x = col.scale_y = 1.2
            for button in button_defs:
                row = col.row(align=True)
                op = row.operator("wm.exec_button", text=button.get("label", "Button"))
                op.script_path = button.get("script_path", "")
                op = row.operator("wm.button_settings", text="", icon='PREFERENCES')
                op.script_path = button.get("script_path", "")
        else:
            grid = layout.grid_flow(columns=2, align=True, row_major=True)
            grid.scale_x = grid.scale_y = 1.2
            for button in button_defs:
                op = grid.operator("wm.exec_button", text=button.get("label", "Button"))
                op.script_path = button.get("script_path", "")


classes = (
    choose_buttons_json, add_button, save_buttons, load_buttons,
    load_preset, load_all_presets, exec_button, edit_button_script,
    button_settings, open_json_folder, Tools_Popover,
)


def register():
    global current_json_path
    current_json_path = None

    bpy.types.Scene.tools_asset_library = bpy.props.EnumProperty(
        name="Asset Library",
        description="Choose the asset library used for saving the buttons JSON and scripts",
        items=asset_library_items,
        update=on_asset_library_change,
    )
    bpy.types.Scene.tools_buttons_edit_mode = bpy.props.BoolProperty(
        name="Buttons edit mode",
        description="Show toolbar buttons in one column with button settings",
        default=False,
    )
    bpy.types.Scene.tools_use_os_text_editor = bpy.props.BoolProperty(
        name="Use external text editor",
        description="Open scripts with the operating system's default text editor",
        default=False,
    )

    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.VIEW3D_PT_tools_active.prepend(toolbar.draw)

    try:
        libraries = bpy.context.preferences.filepaths.asset_libraries
        if libraries and not bpy.context.scene.tools_asset_library:
            bpy.context.scene.tools_asset_library = libraries[0].name
        load_button_defs(get_json_path())
    except Exception as e:
        print(f"CustomTools: could not load default JSON: {e}")


def unregister():
    bpy.types.VIEW3D_PT_tools_active.remove(toolbar.draw)
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
    del bpy.types.Scene.tools_asset_library
    del bpy.types.Scene.tools_buttons_edit_mode
    del bpy.types.Scene.tools_use_os_text_editor


if __name__ == "__main__":
    register()
