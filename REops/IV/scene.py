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

import json
import math
import os

import bpy
from mathutils import Matrix, Quaternion

from ...REutils import write_int_attributes, write_scalar_attribute, set_vertex_normals
from ...REutils.IV.iv_mesh_signature import stamp_tangent_input_hash
from .texture_images import add_material_texture_nodes, get_texture_image_index, load_embedded_images
from .skeleton import create_native_skeleton, attach_native_skin
from .effects import create_light


LOD_ITEMS = (
    ('0', "High", "Read the highest detail models"),
    ('1', "Medium", "Read the medium detail models"),
    ('2', "Low", "Read the low detail models"),
    ('3', "Very Low", "Read the lowest detail models"),
)


#######################################################
def new_data_list():
    return {'objects': [], 'meshes': [], 'armatures': [], 'materials': [], 'collections': [], 'texts': [], 'images': []}


#######################################################
def remove_created_data(created):
    for obj in reversed(created['objects']):
        bpy.data.objects.remove(obj, do_unlink=True)
    for light in reversed(created.get('lights', [])):
        if light.users == 0:
            bpy.data.lights.remove(light)
    for mesh in reversed(created['meshes']):
        if mesh.users == 0:
            bpy.data.meshes.remove(mesh)
    for armature in reversed(created.get('armatures', [])):
        if armature.users == 0:
            bpy.data.armatures.remove(armature)
    for material in reversed(created['materials']):
        if material.users == 0:
            bpy.data.materials.remove(material)
    for image in reversed(created['images']):
        bpy.data.images.remove(image, do_unlink=True)
    for collection in reversed(created['collections']):
        bpy.data.collections.remove(collection)
    for text in reversed(created['texts']):
        bpy.data.texts.remove(text)


#######################################################
def check_vectors(values, count, size, label):
    if len(values) != count:
        raise ValueError(f"{label} count does not match the vertex count.")
    for value in values:
        if len(value) != size or not all(math.isfinite(component) for component in value):
            raise ValueError(f"{label} contains an invalid value.")


#######################################################
def check_drawable(drawable):
    if not drawable.get('geometries'):
        raise ValueError("This drawable has no geometry at the selected detail level.")
    for geometry in drawable['geometries']:
        vertices = geometry['vertices']
        faces = geometry['faces']
        if not vertices or not faces:
            raise ValueError("One of the model's geometries is empty.")
        check_vectors(vertices, len(vertices), 3, "Positions")
        for face in faces:
            if len(face) != 3 or any(not isinstance(index, int) or index < 0 or index >= len(vertices) for index in face):
                raise ValueError("A triangle points outside the model's vertex list.")
        if geometry.get('normals'):
            check_vectors(geometry['normals'], len(vertices), 3, "Normals")
        for values in geometry.get('uv_layers', []):
            check_vectors(values, len(vertices), 2, "Texture coordinates")
        for values in geometry.get('color_layers', []):
            check_vectors(values, len(vertices), 4, "Vertex colors")
        material_index = geometry.get('material_index', 0)
        if not isinstance(material_index, int) or not 0 <= material_index < 4096:
            raise ValueError("The model contains an invalid material index.")


#######################################################
def set_source_properties(item, drawable):
    item['blendr_game'] = 'IV'
    item['blendr_name'] = drawable['name']
    item['blendr_source'] = str(drawable.get('source_path', ''))
    item['blendr_offset'] = int(drawable.get('source_offset', 0))
    item['blendr_lod'] = int(drawable.get('lod', 0))
    lod_distances = drawable.get('lod_distances', [])
    lod = drawable.get('lod', 0)
    if 0 <= lod < len(lod_distances) and math.isfinite(lod_distances[lod]):
        item['blendr_lod_distance'] = float(lod_distances[lod])
    if drawable.get('source_type'):
        item['blendr_source_type'] = str(drawable['source_type'])
    if drawable.get('resource_version') is not None:
        item['blendr_resource_version'] = int(drawable['resource_version'])
    if drawable.get('archive_entry_name'):
        item['blendr_archive_entry_name'] = str(drawable['archive_entry_name'])
        item['blendr_archive_entry_name_known'] = bool(drawable.get('archive_entry_name_known', False))
    if drawable.get('definition_name'):
        item['blendr_definition_name'] = drawable['definition_name']
    if drawable.get('name_hash') is not None:
        item['blendr_name_hash'] = f"{drawable['name_hash']:08X}"
    if drawable.get('archive_path'):
        item['blendr_archive'] = str(drawable['archive_path'])
        item['blendr_archive_offset'] = int(drawable.get('archive_offset', 0))
    if drawable.get('warnings'):
        item['blendr_warnings'] = json.dumps(drawable['warnings'], ensure_ascii=False)


#######################################################
def create_materials(drawable, created):
    material_count = max(geometry.get('material_index', 0) for geometry in drawable['geometries']) + 1
    name = os.path.splitext(drawable['name'])[0]
    descriptions = drawable.get('materials', [])
    image_index = get_texture_image_index()
    materials = []
    for index in range(material_count):
        material = bpy.data.materials.new(name=f"{name}_Material_{index}")
        created['materials'].append(material)
        material.diffuse_color = (0.65, 0.65, 0.65, 1.0)
        material.use_nodes = True
        shader = material.node_tree.nodes.get('Principled BSDF')
        if shader is not None:
            shader.inputs['Base Color'].default_value = (0.65, 0.65, 0.65, 1.0)
            shader.inputs['Roughness'].default_value = 0.72
        material['blendr_material_index'] = index
        material['blendr_game'] = 'IV'
        material['blendr_preview_material'] = True
        if index < len(descriptions):
            material['blendr_source_material'] = json.dumps(descriptions[index], ensure_ascii=False)
            add_material_texture_nodes(material, descriptions[index], image_index)
        materials.append(material)
    return materials


#######################################################
def create_source_attributes(mesh, geometry):
    mesh['blendr_vertex_format'] = json.dumps(geometry.get('vertex_format', {}))
    mesh['blendr_color_byte_order'] = geometry.get('color_byte_order', 'file_order')
    for key, attribute_type in (('normals', 'FLOAT'), ('blend_indices', 'INT'), ('blend_weights', 'FLOAT'), ('tangents', 'FLOAT'), ('binormals', 'FLOAT')):
        values = geometry.get(key, [])
        if not values:
            continue
        if len(values) != len(mesh.vertices):
            raise ValueError(f"The {key} count does not match the vertex count.")
        for component in range(len(values[0])):
            write_scalar_attribute(mesh, f"blendr_{key}_{component}", attribute_type, 'POINT',
                                   [value[component] for value in values])


#######################################################
def create_semantic_attributes(mesh, geometry, geometry_index):
    """Store decoded source identities independently of editable mesh data."""
    model_index = int(geometry.get('model_index', 0))
    source_geometry_index = int(geometry.get('geometry_index', geometry_index))
    material_index = int(geometry.get('material_index', 0))
    definitions = (
        ('blendr_source_vertex_index', 'POINT', [vertex.index for vertex in mesh.vertices]),
        ('blendr_source_triangle_index', 'FACE', [polygon.index for polygon in mesh.polygons]),
        ('blendr_source_material_index', 'FACE', [material_index] * len(mesh.polygons)),
        ('blendr_source_model_index', 'FACE', [model_index] * len(mesh.polygons)),
        ('blendr_source_geometry_index', 'FACE', [source_geometry_index] * len(mesh.polygons)),
        ('blendr_source_vertex_index_corner', 'CORNER', [loop.vertex_index for loop in mesh.loops]),
        ('blendr_source_triangle_corner', 'CORNER', [corner for polygon in mesh.polygons for corner in range(polygon.loop_total)]),
    )
    write_int_attributes(mesh, definitions)


#######################################################
def create_drawable(context, drawable, created, parent=None, link=True, flip_v=False):
    check_drawable(drawable)
    name = drawable.get('definition_name') or os.path.splitext(drawable['name'])[0]
    collection = bpy.data.collections.new(name=name)
    created['collections'].append(collection)
    if link:
        parent = context.scene.collection if parent is None else parent
        parent.children.link(collection)
    set_source_properties(collection, drawable)
    materials = create_materials(drawable, created)

    geometry_objects = []
    for geometry_index, geometry in enumerate(drawable['geometries']):
        geometry_name = geometry.get('name') or f"{name}_Geometry_{geometry_index}"
        mesh = bpy.data.meshes.new(name=geometry_name)
        created['meshes'].append(mesh)
        mesh.from_pydata(geometry['vertices'], [], geometry['faces'])
        mesh.update()
        if len(mesh.vertices) != len(geometry['vertices']) or len(mesh.polygons) != len(geometry['faces']):
            raise ValueError("Blender changed the geometry counts during import.")
        # Stamp legacy custom layers before UVs and split normals are set.
        create_semantic_attributes(mesh, geometry, geometry_index)
        create_source_attributes(mesh, geometry)

        uv_indices = geometry.get('uv_layer_indices', list(range(len(geometry.get('uv_layers', [])))))
        for index, values in zip(uv_indices, geometry.get('uv_layers', [])):
            layer = mesh.uv_layers.new(name='UVMap' if index == 0 else f"UVMap_{index}")
            for loop in mesh.loops:
                u, v = values[loop.vertex_index]
                layer.data[loop.index].uv = (u, 1.0 - v if flip_v else v)
        color_indices = geometry.get('color_layer_indices', list(range(len(geometry.get('color_layers', [])))))
        for index, values in zip(color_indices, geometry.get('color_layers', [])):
            name_color = 'Color' if index == 0 else f"Color_{index}"
            if hasattr(mesh, 'color_attributes'):
                layer = mesh.color_attributes.new(name=name_color, type='FLOAT_COLOR', domain='POINT')
                for vertex, value in zip(layer.data, values):
                    vertex.color = value
            else:
                layer = mesh.vertex_colors.new(name=name_color)
                for loop in mesh.loops:
                    layer.data[loop.index].color = values[loop.vertex_index]
        normals = geometry.get('normals')
        if normals:
            for polygon in mesh.polygons:
                polygon.use_smooth = True
            set_vertex_normals(mesh, normals)
        stamp_tangent_input_hash(mesh)

        for material in materials:
            mesh.materials.append(material)
        material_index = geometry.get('material_index', 0)
        for polygon in mesh.polygons:
            polygon.material_index = material_index

        obj = bpy.data.objects.new(name=geometry_name, object_data=mesh)
        created['objects'].append(obj)
        collection.objects.link(obj)
        set_source_properties(obj, drawable)
        obj['blendr_source_format'] = str(drawable.get('source_type') or os.path.splitext(str(drawable.get('source_path', '')))[1].lower().lstrip('.') or 'drawable')
        obj['blendr_source_vertex_count'] = len(geometry['vertices'])
        obj['blendr_source_triangle_count'] = len(geometry['faces'])
        obj['blendr_source_loop_count'] = len(mesh.loops)
        obj['blendr_source_material_name'] = materials[material_index].name
        obj['blendr_geometry_offset'] = int(geometry.get('source_offset', 0))
        obj['blendr_material_index'] = material_index
        obj['blendr_model_index'] = int(geometry.get('model_index', 0))
        obj['blendr_model_bone_index'] = int(geometry.get('model_bone_index', 0))
        obj['blendr_model_skinned'] = bool(geometry.get('model_skinned', False))
        obj['blendr_geometry_index'] = int(geometry.get('geometry_index', geometry_index))
        if geometry.get('transform') is not None:
            obj.matrix_local = Matrix(geometry['transform'])
        if geometry.get('blend_indices'):
            obj['blendr_has_skin_data'] = True
        if geometry.get('bone_palette'):
            obj['blendr_bone_palette'] = geometry['bone_palette']
        geometry_objects.append((obj, geometry))

    # Keep the real skeleton and map each geometry's palette onto its bones.
    if drawable.get('skeleton_offset') is not None or drawable.get('skeleton'):
        for obj, geometry in geometry_objects:
            obj['blendr_has_skeleton_data'] = True
        if drawable.get('skeleton'):
            collection['blendr_skeleton_metadata'] = json.dumps(drawable['skeleton'])
            try:
                rig, skeleton = create_native_skeleton(context, collection, name + '_Skeleton', drawable['skeleton'])
            except ValueError as error:
                collection['blendr_skeleton_import_warning'] = str(error)
                drawable.setdefault('warnings', []).append('The skeleton was not reconstructed: ' + str(error))
                for obj, geometry in geometry_objects:
                    obj['blendr_missing_skeleton'] = str(error)
            else:
                created['objects'].append(rig)
                created.setdefault('armatures', []).append(rig.data)
                for obj, geometry in geometry_objects:
                    if geometry.get('blend_weights'):
                        attach_native_skin(obj, geometry, rig, skeleton)
                    else:
                        # Keep a rigid mesh linked to the drawable's skeleton.
                        obj.parent = rig
        else:
            collection['blendr_skeleton_import_warning'] = 'The source skeleton could not be decoded.'
            for obj, geometry in geometry_objects:
                obj['blendr_missing_skeleton'] = 'The source skeleton could not be decoded.'
    for light_index, light in enumerate(drawable.get('lights', [])):
        create_light(collection, f'{name}_Light_{light_index}', light, created)
    if drawable.get('warnings'):
        collection['blendr_warnings'] = json.dumps(drawable['warnings'], ensure_ascii=False)
    return collection


#######################################################
def select_objects(context, objects):
    for obj in list(context.selected_objects):
        obj.select_set(False)
    visible = [obj for obj in objects if obj.name in context.view_layer.objects]
    meshes = [obj for obj in visible if obj.type == 'MESH']
    if meshes:
        visible = meshes
    for obj in visible:
        obj.select_set(True)
    if visible:
        context.view_layer.objects.active = visible[0]


#######################################################
def restore_selection(context, selected, active):
    for obj in list(context.selected_objects):
        obj.select_set(False)
    for obj in selected:
        if obj.name in context.view_layer.objects:
            obj.select_set(True)
    if active is None or active.name in context.view_layer.objects:
        context.view_layer.objects.active = active


#######################################################
def create_report(created, name, report):
    text = bpy.data.texts.new(name=name)
    created['texts'].append(text)
    text.write(json.dumps(report, indent=2, ensure_ascii=False) + '\n')
    return text


#######################################################
def import_drawables(context, drawables, title=None, report=None, flip_v=False):
    if not drawables:
        raise ValueError("No matching drawable geometry was found.")
    for drawable in drawables:
        check_drawable(drawable)
    selected = list(context.selected_objects)
    active = context.view_layer.objects.active
    created = new_data_list()
    try:
        embedded = load_embedded_images(drawables, created['images'])
        parent = None
        if title:
            parent = bpy.data.collections.new(name=title)
            created['collections'].append(parent)
            context.scene.collection.children.link(parent)
        collections = []
        for drawable in drawables:
            collection = create_drawable(context, drawable, created, parent=parent, flip_v=flip_v)
            collections.append(collection)
        if report is not None:
            report['embedded_textures'] = embedded
            report['skeleton_warnings'] = [collection['blendr_skeleton_import_warning']
                                           for collection in collections
                                           if collection.get('blendr_skeleton_import_warning')]
            create_report(created, 'BlenDR IV import report', report)
        select_objects(context, created['objects'])
    except Exception:
        remove_created_data(created)
        restore_selection(context, selected, active)
        raise
    warnings = [collection['blendr_skeleton_import_warning'] for collection in collections
                if collection.get('blendr_skeleton_import_warning')]
    geometry_warnings = [
        f"{geometry.get('name', drawable.get('name', 'Geometry'))}: {warning}"
        for drawable in drawables for geometry in drawable.get('geometries', [])
        for warning in geometry.get('warnings', [])
    ]
    return {'model_count': len(collections), 'geometry_count': len(created['meshes']),
            'collections': collections, 'skeleton_warnings': warnings,
            'geometry_warnings': geometry_warnings}


#######################################################
def set_definition_properties(obj, definition):
    obj['blendr_model_name'] = definition['name']
    obj['blendr_model_hash'] = f"{definition['name_hash']:08X}"
    obj['blendr_txd_name'] = definition.get('txd_name', '')
    obj['blendr_draw_distance'] = float(definition.get('draw_distance', 0.0))
    obj['blendr_definition'] = json.dumps(definition, ensure_ascii=False)


#######################################################
def create_placement(parent, instance, created, model_collection=None):
    name = instance.get('model_name') or f"Model_{instance['model_hash']:08X}"
    obj = bpy.data.objects.new(name=f"{name}_{instance['index']:04d}", object_data=None)
    created['objects'].append(obj)
    parent.objects.link(obj)
    obj.location = instance['position']
    x, y, z, w = instance['rotation']
    obj.rotation_mode = 'QUATERNION'
    obj.rotation_quaternion = Quaternion((w, x, y, z))
    obj['blendr_game'] = 'IV'
    obj['blendr_instance_index'] = instance['index']
    obj['blendr_model_hash'] = f"{instance['model_hash']:08X}"
    obj['blendr_lod_index'] = instance['lod_index']
    obj['blendr_instance_flags'] = f"{instance['flags']:08X}"
    obj['blendr_placement'] = json.dumps({key: value for key, value in instance.items() if key != 'definition'}, ensure_ascii=False)
    if instance.get('definition') is not None:
        set_definition_properties(obj, instance['definition'])
    if model_collection is None:
        obj.empty_display_type = 'PLAIN_AXES'
        obj.empty_display_size = 2.0
        obj['blendr_missing_model'] = True
    else:
        obj.instance_type = 'COLLECTION'
        obj.instance_collection = model_collection
        obj['blendr_missing_model'] = False
    return obj
