# # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # #
#      *     *       *                 *       *       *         *    #
#  *      //   ) )      *        *       //    ) ) //   ) )           #
#        //___/ /  //  ___   *    __ *  //    / / //___/ /     *      #
#   *   / __  (   // //___) ) //   ) ) //    / / / ___ (              #
#      //    ) ) // //       //   / / //    / / //   | |   *      *   #
#     //____/ / // ((____   //   / / //____/ / //    | |              #
# BlenDR - Blender scripts to work with R* RAGE/openFormat file types #
# 2024 - 2027 SpicyBung                                               #
# # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # #
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.

# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.

# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

import math
import os

import bpy

from bpy.types import Operator
from bpy.props import EnumProperty, IntProperty, StringProperty
from bpy_extras.io_utils import ImportHelper

from ...RELib.VI.zdr import read_zdr
from ...RELib.VI.idr import read_idr
from ...RELib.VI.hashdr import read_hashdr
from ...REutils.VI.vi_mesh_signatures import stamp_geometry_signature
from ...RELib.VI.rpf9 import read_rpf_drawables


LOD_ITEMS = (
    ('0', "High", "Read the highest detail models"),
    ('1', "Medium", "Read the medium detail models"),
    ('2', "Low", "Read the low detail models"),
    ('3', "Very Low", "Read the lowest detail models"),
)


#######################################################
def check_drawable(drawable):
    geometries = drawable['geometries']
    if not geometries:
        raise ValueError("This drawable has no geometry at the selected detail level.")

    for geometry in geometries:
        vertices = geometry['vertices']
        faces = geometry['faces']
        if not vertices or not faces:
            raise ValueError("One of the model's geometries is empty.")

        for vertex in vertices:
            if len(vertex) != 3 or not all(math.isfinite(value) for value in vertex):
                raise ValueError("The model contains an invalid vertex.")

        for face in faces:
            if len(face) != 3:
                raise ValueError("The model contains a face that is not a triangle.")
            for index in face:
                if not isinstance(index, int) or index < 0 or index >= len(vertices):
                    raise ValueError("A face points outside the model's vertex list.")

        texcoords = geometry.get('texcoords')
        if texcoords is not None:
            if len(texcoords) != len(vertices):
                raise ValueError("The UV count does not match the vertex count.")
            for texcoord in texcoords:
                if len(texcoord) != 2 or not all(math.isfinite(value) for value in texcoord):
                    raise ValueError("The model contains an invalid UV coordinate.")

        material_index = geometry.get('material_index', 0)
        if not isinstance(material_index, int) or not 0 <= material_index < 4096:
            raise ValueError("The model contains an invalid material index.")


#######################################################
def remove_created_data(created):
    for obj in reversed(created['objects']):
        bpy.data.objects.remove(obj, do_unlink=True)
    for mesh in reversed(created['meshes']):
        if mesh.users == 0:
            bpy.data.meshes.remove(mesh)
    for material in reversed(created['materials']):
        if material.users == 0:
            bpy.data.materials.remove(material)
    for collection in reversed(created['collections']):
        bpy.data.collections.remove(collection)


#######################################################
def create_drawable(context, drawable, created):
    name = os.path.splitext(drawable['name'])[0]
    collection = bpy.data.collections.new(name=name)
    created['collections'].append(collection)
    context.scene.collection.children.link(collection)
    collection['blendr_game'] = 'VI'
    collection['blendr_format'] = drawable.get('format', '')
    collection['blendr_name'] = drawable['name']
    collection['blendr_source'] = drawable['source_path']
    collection['blendr_offset'] = drawable['source_offset']
    collection['blendr_lod'] = drawable['lod']

    material_count = max(geometry.get('material_index', 0) for geometry in drawable['geometries']) + 1
    materials = []
    for material_index in range(material_count):
        material = bpy.data.materials.new(name=f"{name}_Material_{material_index}")
        created['materials'].append(material)
        material.diffuse_color = (0.65, 0.65, 0.65, 1.0)
        material['blendr_material_index'] = material_index
        materials.append(material)

    for geometry_index, geometry in enumerate(drawable['geometries']):
        geometry_name = geometry.get('name') or f"{name}_Geometry_{geometry_index}"
        mesh = bpy.data.meshes.new(name=geometry_name)
        created['meshes'].append(mesh)
        mesh.from_pydata(geometry['vertices'], [], geometry['faces'])
        mesh.update()

        if len(mesh.vertices) != len(geometry['vertices']) or len(mesh.polygons) != len(geometry['faces']):
            raise ValueError("Blender changed the model's vertex or face count during import.")

        texcoords = geometry.get('texcoords')
        if texcoords is not None:
            uv_map = mesh.uv_layers.new(name="UVMap")
            for loop in mesh.loops:
                uv_map.data[loop.index].uv = texcoords[loop.vertex_index]

        for material in materials:
            mesh.materials.append(material)
        material_index = geometry.get('material_index', 0)
        for polygon in mesh.polygons:
            polygon.material_index = material_index

        stamp_geometry_signature(mesh)
        obj = bpy.data.objects.new(name=geometry_name, object_data=mesh)
        created['objects'].append(obj)
        obj['blendr_game'] = 'VI'
        obj['blendr_name'] = drawable['name']
        obj['blendr_source'] = drawable['source_path']
        obj['blendr_offset'] = drawable['source_offset']
        obj['blendr_geometry_offset'] = geometry.get('source_offset', 0)
        obj['blendr_material_index'] = material_index
        obj['blendr_lod'] = drawable['lod']
        collection.objects.link(obj)

    vertex_count = sum(len(geometry['vertices']) for geometry in drawable['geometries'])
    face_count = sum(len(geometry['faces']) for geometry in drawable['geometries'])
    print(f"  {drawable['name']}: {vertex_count:,} vertices, {face_count:,} triangles")
    for warning in drawable.get('warnings', []):
        print(f"  {warning}")


#######################################################
def import_drawables(context, drawables):
    if not drawables:
        raise ValueError("No matching drawables were found.")

    # Read the whole model first. A bad file should not leave half a model behind.
    for drawable in drawables:
        check_drawable(drawable)

    selected_objects = list(context.selected_objects)
    active_object = context.view_layer.objects.active
    created = {'objects': [], 'meshes': [], 'materials': [], 'collections': []}
    try:
        for drawable in drawables:
            create_drawable(context, drawable, created)
        for obj in selected_objects:
            obj.select_set(False)
        for obj in created['objects']:
            obj.select_set(True)
        context.view_layer.objects.active = created['objects'][0]
    except Exception:
        remove_created_data(created)
        for obj in selected_objects:
            obj.select_set(True)
        context.view_layer.objects.active = active_object
        raise

    return len(created['objects'])


#######################################################
class DrawableImportMixin:
    graphics_path: StringProperty(
        name="Graphics File",
        description="Leave this blank to use the matching .graphics.bin file",
        subtype='FILE_PATH',
        default="",
    )
    lod: EnumProperty(name="Detail Level", items=LOD_ITEMS, default='0')

    def draw(self, context):
        self.layout.prop(self, "lod")
        self.layout.prop(self, "graphics_path")

    def execute(self, context):
        try:
            filename = os.path.basename(self.filepath)
            print(f"\n ...BEGIN READING FOR {filename}...\n")
            readers = {'zdr': read_zdr, 'idr': read_idr, '#dr': read_hashdr}
            reader = readers[self.drawable_format]
            if self.drawable_format == 'zdr':
                drawable = reader(self.filepath, graphics_path=self.graphics_path,
                                  lod=int(self.lod), expected_format='zdr')
            else:
                drawable = reader(self.filepath, graphics_path=self.graphics_path,
                                  lod=int(self.lod))
            geometry_count = import_drawables(context, [drawable])
        except Exception as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}

        self.report({'INFO'}, f"Imported {drawable['name']} ({geometry_count} mesh parts)")
        return {'FINISHED'}


#######################################################
class IMPORT_OT_zdr_reader(DrawableImportMixin, Operator, ImportHelper):
    bl_idname = "import_scene.zdr_reader"
    bl_label = "Import GTA VI Model"
    bl_options = {'REGISTER', 'UNDO'}
    filename_ext = ".zdr"
    drawable_format = "zdr"
    filter_glob: StringProperty(default="*.zdr;*.system.bin", options={'HIDDEN'})


#######################################################
class IMPORT_OT_idr_reader(DrawableImportMixin, Operator, ImportHelper):
    bl_idname = "import_scene.idr_reader"
    bl_label = "Import GTA VI IDR"
    bl_options = {'REGISTER', 'UNDO'}
    filename_ext = ".idr"
    drawable_format = "idr"
    filter_glob: StringProperty(default="*.idr;*.system.bin", options={'HIDDEN'})


#######################################################
class IMPORT_OT_hashdr_reader(DrawableImportMixin, Operator, ImportHelper):
    bl_idname = "import_scene.hashdr_reader"
    bl_label = "Import GTA VI #DR"
    bl_options = {'REGISTER', 'UNDO'}
    filename_ext = ".#dr"
    drawable_format = "#dr"
    filter_glob: StringProperty(default="*.#dr;*.system.bin", options={'HIDDEN'})


#######################################################
class IMPORT_OT_rpf9_drawables(Operator, ImportHelper):
    bl_idname = "import_scene.rpf9_drawables"
    bl_label = "Import GTA VI Models from RPF"
    bl_options = {'REGISTER', 'UNDO'}
    filename_ext = ".rpf"

    filter_glob: StringProperty(default="*.rpf;*.rpf.*", options={'HIDDEN'})
    name_filter: StringProperty(
        name="Model Name",
        description="Read models whose names contain this text; leave blank to read any model",
        default="",
    )
    max_models: IntProperty(
        name="Model Limit",
        description="Stop after this many models",
        default=2,
        min=1,
        max=100,
    )
    lod: EnumProperty(name="Detail Level", items=LOD_ITEMS, default='0')

    def draw(self, context):
        self.layout.prop(self, "name_filter")
        self.layout.prop(self, "max_models")
        self.layout.prop(self, "lod")

    def execute(self, context):
        try:
            filename = os.path.basename(self.filepath)
            print(f"\n ...BEGIN READING FOR {filename}...\n")
            drawables = list(read_rpf_drawables(
                self.filepath,
                name_filter=self.name_filter,
                max_models=self.max_models,
                lod=int(self.lod),
            ))
            geometry_count = import_drawables(context, drawables)
        except Exception as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}

        self.report({'INFO'}, f"Imported {len(drawables)} models ({geometry_count} mesh parts)")
        return {'FINISHED'}


classes = (
    IMPORT_OT_zdr_reader,
    IMPORT_OT_idr_reader,
    IMPORT_OT_hashdr_reader,
    IMPORT_OT_rpf9_drawables,
)


#######################################################
def register():
    for cls in classes:
        bpy.utils.register_class(cls)


#######################################################
def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
