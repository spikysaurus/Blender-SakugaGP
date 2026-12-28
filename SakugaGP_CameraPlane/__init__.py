bl_info = {
    "name": "SakugaGP - CameraPlane",
    "author": "Sadewoo (Spikysaurus)",
    "version": (0, 0, 1),
    "blender": (5, 3, 0),
    "location": "View3D > Sidebar > SakugaGP > Camera Plane",
    "description": "Create a camera-fitted plane with a transparent image",
    "doc_url": "https://spikysaurus.github.io/",
    "category": "Object",
}

import bpy
from array import array
from mathutils import Vector
from bpy.props import FloatProperty


class OBJECT_OT_camera_transparent_plane(bpy.types.Operator):
    bl_idname = "object.camera_transparent_plane"
    bl_label = "Add Blank Image Plane"
    bl_options = {'REGISTER', 'UNDO'}

    size_scale: FloatProperty(
        name="Size Scale",
        description="Scale the plane relative to the camera frame",
        default=1.0,
        min=0.001,
    )
    distance: FloatProperty(
        name="Distance",
        description="Distance in front of the camera",
        default=1.0,
        min=0.001,
    )

    def execute(self, context):
        scene = context.scene
        camera = scene.camera

        if camera is None or camera.type != 'CAMERA':
            self.report({'ERROR'}, "Set an active camera in the scene first")
            return {'CANCELLED'}

        frame = camera.data.view_frame(scene=scene)
        width = max(v.x for v in frame) - min(v.x for v in frame)
        height = max(v.y for v in frame) - min(v.y for v in frame)
        depth = abs(sum(v.z for v in frame) / len(frame))

        if width <= 0 or height <= 0 or depth <= 0:
            self.report({'ERROR'}, "Could not calculate the camera frame")
            return {'CANCELLED'}

        factor = self.distance / depth if camera.data.type == 'PERSP' else 1.0
        width *= factor * self.size_scale
        height *= factor * self.size_scale

        mesh = bpy.data.meshes.new("CameraImagePlaneMesh")
        mesh.from_pydata(
            [
                (-width / 2, -height / 2, 0),
                ( width / 2, -height / 2, 0),
                ( width / 2,  height / 2, 0),
                (-width / 2,  height / 2, 0),
            ],
            [],
            [(0, 1, 2, 3)],
        )
        mesh.update()

        uv = mesh.uv_layers.new(name="UVMap")
        for loop, coord in zip(
            uv.data, ((0, 0), (1, 0), (1, 1), (0, 1))
        ):
            loop.uv = coord

        plane = bpy.data.objects.new("Camera Image Plane", mesh)
        scene.collection.objects.link(plane)

        rotation = camera.matrix_world.to_quaternion()
        plane.rotation_euler = rotation.to_euler()
        plane.location = camera.matrix_world.translation + rotation @ Vector(
            (0, 0, -self.distance)
        )

        scale = scene.render.resolution_percentage / 100
        image_width = max(1, round(scene.render.resolution_x * scale))
        image_height = max(1, round(scene.render.resolution_y * scale))

        image = bpy.data.images.new(
            name="Camera Plane Image",
            width=image_width,
            height=image_height,
            alpha=True,
        )
        image.pixels.foreach_set(
            array('f', [0.0]) * (image_width * image_height * 4)
        )
        image.update()

        mat = bpy.data.materials.new("Camera Plane Image Material")
        mat.use_nodes = True
        nodes = mat.node_tree.nodes
        links = mat.node_tree.links
        nodes.clear()

        texture = nodes.new("ShaderNodeTexImage")
        texture.image = image
        texture.interpolation = 'Closest'
        texture.location = (-400, 0)

        shader = nodes.new("ShaderNodeBsdfPrincipled")
        shader.location = (-100, 0)

        output = nodes.new("ShaderNodeOutputMaterial")
        output.location = (200, 0)

        links.new(texture.outputs["Color"], shader.inputs["Base Color"])
        links.new(texture.outputs["Alpha"], shader.inputs["Alpha"])
        links.new(shader.outputs["BSDF"], output.inputs["Surface"])

        if hasattr(mat, "surface_render_method"):
            mat.surface_render_method = 'DITHERED'
        elif hasattr(mat, "blend_method"):
            mat.blend_method = 'BLEND'

        mesh.materials.append(mat)

        for obj in context.view_layer.objects:
            obj.select_set(False)
        plane.select_set(True)
        context.view_layer.objects.active = plane

        return {'FINISHED'}


class VIEW3D_PT_camera_transparent_plane(bpy.types.Panel):
    bl_label = "Camera Plane"
    bl_idname = "VIEW3D_PT_camera_transparent_plane"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "SakugaGP"

    def draw(self, context):
        self.layout.operator(
            OBJECT_OT_camera_transparent_plane.bl_idname,
            icon='IMAGE_DATA',
        )


classes = (
    OBJECT_OT_camera_transparent_plane,
    VIEW3D_PT_camera_transparent_plane,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()
