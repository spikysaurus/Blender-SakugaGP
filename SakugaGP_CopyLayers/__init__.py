bl_info = {
    "name" : "SakugaGP - Copy Layers",
    "author" : "Sadewoo (Spikysaurus)", 
    "description" : "Copy Layers",
    "blender" : (5, 3, 0),
    "version" : (0, 0, 1),
    "location" : "",
    "warning" : "",
    "doc_url": "https://spikysaurus.github.io/", 
    "tracker_url": "", 
    "category" : "Animation" 
}


import bpy


def children_of(item):
    children = getattr(item, "children", None)
    return children if children is not None else None


def item_selected(item):
    return bool(getattr(item, "select", False))


def selected_top_level(collection, parent_selected=False):
    result = []
    for item in collection:
        selected = item_selected(item)
        if selected and not parent_selected:
            result.append(item)

        children = children_of(item)
        if children is not None:
            result.extend(
                selected_top_level(children, parent_selected or selected)
            )
    return result


def prune_unselected(collection, parent_selected=False):
    has_kept_item = False

    for item in list(collection):
        selected = item_selected(item) or parent_selected
        children = children_of(item)

        if children is not None:
            child_kept = prune_unselected(children, selected)
            keep = selected or child_kept
        else:
            keep = selected

        if keep:
            has_kept_item = True
        else:
            collection.remove(item)

    return has_kept_item

def remove_source_items(source, items):
    for item in reversed(items):
        try:
            source.data.layers.remove(item)
        except (TypeError, RuntimeError, ReferenceError):
            pass


def grease_pencil_objects(self, context):
    active = context.active_object
    return [
        (obj.name, obj.name, "")
        for obj in bpy.data.objects
        if obj.type == 'GREASEPENCIL' and obj.data and obj != active
    ]


def make_selected_layers_copy(source, collection):
    selected = selected_top_level(source.data.layers)
    if not selected:
        return None, None

    data = source.data.copy()
    temp = bpy.data.objects.new(source.name + "_SelectedLayers", data)
    collection.objects.link(temp)
    temp.matrix_world = source.matrix_world.copy()

    try:
        prune_unselected(temp.data.layers)
    except Exception:
        bpy.data.objects.remove(temp, do_unlink=True)
        raise

    return temp, selected


class GP_OT_copy_selected_to_new(bpy.types.Operator):
    bl_idname = "gp.copy_selected_layers_to_new"
    bl_label = "Copy Selected Layers to New Object"
    bl_options = {'REGISTER', 'UNDO'}

    remove_from_source: bpy.props.BoolProperty(
        name="Remove Selected Layers from Source",
        description="Remove selected layers and groups from the original after copying",
        default=False,
    )

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return bool(obj and obj.type == 'GREASEPENCIL' and obj.data)

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, context):
        self.layout.prop(self, "remove_from_source")

    def execute(self, context):
        source = context.active_object
        collection = (
            source.users_collection[0]
            if source.users_collection
            else context.scene.collection
        )

        try:
            new_obj, selected = make_selected_layers_copy(source, collection)
        except Exception as exc:
            self.report({'ERROR'}, f"Could not copy selected layers: {exc}")
            return {'CANCELLED'}

        if not new_obj:
            self.report({'WARNING'}, "No Grease Pencil layers or groups selected")
            return {'CANCELLED'}

        new_obj.name = source.name + "_Layers"

        for obj in context.view_layer.objects:
            obj.select_set(False)
        new_obj.select_set(True)
        context.view_layer.objects.active = new_obj

        if self.remove_from_source:
            remove_source_items(source, selected)

        self.report({'INFO'}, f"Created {new_obj.name}")
        return {'FINISHED'}


class GP_OT_copy_selected_to_existing(bpy.types.Operator):
    bl_idname = "gp.copy_selected_layers_to_existing"
    bl_label = "Copy Selected Layers to Existing Object"
    bl_options = {'REGISTER', 'UNDO'}

    target_name: bpy.props.EnumProperty(
        name="Target Grease Pencil",
        description="Grease Pencil object to receive the copied layers",
        items=grease_pencil_objects,
    )

    remove_from_source: bpy.props.BoolProperty(
        name="Remove Selected Layers from Source",
        description="Remove selected layers and groups from the original after copying",
        default=False,
    )

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return bool(obj and obj.type == 'GREASEPENCIL' and obj.data)

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "target_name", text="Target")
        layout.prop(self, "remove_from_source")

    def execute(self, context):
        source = context.active_object
        target = bpy.data.objects.get(self.target_name)

        if not target or target.type != 'GREASEPENCIL' or not target.data:
            self.report({'ERROR'}, "Choose a valid target Grease Pencil object")
            return {'CANCELLED'}

        if target == source:
            self.report({'ERROR'}, "The target must be a different object")
            return {'CANCELLED'}

        collection = (
            source.users_collection[0]
            if source.users_collection
            else context.scene.collection
        )

        try:
            temp, selected = make_selected_layers_copy(source, collection)
        except Exception as exc:
            self.report({'ERROR'}, f"Could not prepare selected layers: {exc}")
            return {'CANCELLED'}

        if not temp:
            self.report({'WARNING'}, "No Grease Pencil layers or groups selected")
            return {'CANCELLED'}

        try:
            for obj in context.view_layer.objects:
                obj.select_set(False)

            target.select_set(True)
            temp.select_set(True)
            context.view_layer.objects.active = target

            with context.temp_override(
                active_object=target,
                object=target,
                selected_objects=[target, temp],
                selected_editable_objects=[target, temp],
            ):
                bpy.ops.object.join()

        except Exception as exc:
            if temp.name in bpy.data.objects:
                bpy.data.objects.remove(temp, do_unlink=True)
            self.report({'ERROR'}, f"Could not join copied layers to target: {exc}")
            return {'CANCELLED'}

        for obj in context.view_layer.objects:
            obj.select_set(False)
        target.select_set(True)
        context.view_layer.objects.active = target

        if self.remove_from_source:
            remove_source_items(source, selected)

        self.report({'INFO'}, f"Copied selected layers to {target.name}")
        return {'FINISHED'}


class VIEW3D_PT_copy_selected_gp_layers(bpy.types.Panel):
    bl_label = "Copy Layers"
    bl_idname = "VIEW3D_PT_copy_selected_gp_layers"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "SakugaGP"

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return bool(obj and obj.type == 'GREASEPENCIL' and obj.data)

    def draw(self, context):
        layout = self.layout
        layout.label(text="Copy layers to : ")
        col = layout.column(align=True)
        col.operator(
            GP_OT_copy_selected_to_new.bl_idname,
            text="New Object",
            icon='DUPLICATE',
        )
        col.operator(
            GP_OT_copy_selected_to_existing.bl_idname,
            text="Existing Object",
            icon='DUPLICATE',
        )


classes = (
    GP_OT_copy_selected_to_new,
    GP_OT_copy_selected_to_existing,
    VIEW3D_PT_copy_selected_gp_layers,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()
