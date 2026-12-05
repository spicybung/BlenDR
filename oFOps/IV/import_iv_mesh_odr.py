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

import os
import math
import bpy

from mathutils import Vector
from bpy.types import Operator
from bpy.props import BoolProperty, CollectionProperty, StringProperty
from bpy_extras.io_utils import ImportHelper
from ...oFLib.IV.iv_openformat_import import parse_mesh, parse_skeleton, read_blocks, walk_blocks
from .iv_skeleton_import import create_skeleton, attach_skin
from ...oFLib.IV.iv_openformat_lights import parse_light_file
from ...REops.IV.effects import create_light
from ...REops.IV.scene import create_semantic_attributes, create_source_attributes
from ...REutils import set_vertex_normals, write_int_attribute


LOD_ORDER = ("high", "med", "low", "vlow")
LOD_SUFFIXES = ("_high", "_med", "_low", "_vlow")


class ImportOpenIVFormats(Operator, ImportHelper):
    bl_idname = "import_scene.openiv_formats"
    bl_label = "Import OpenIV openFormats"
    bl_options = {'REGISTER', 'UNDO'}
    filename_ext = ".odr"

    filter_glob: StringProperty(default="*.odr;*.mesh", options={'HIDDEN'}, maxlen=255)

    files: CollectionProperty(
        name="File Path",
        type=bpy.types.OperatorFileListElement
    )

    import_all_lods: BoolProperty(
        name="Import All ODR LODs",
        description="Import high, med, low and vlow meshes referenced by the selected ODR",
        default=True
    )

    apply_odr_materials: BoolProperty(
        name="Use ODR Shader Materials",
        description="Create Blender materials from the shader records in the matching ODR file",
        default=True
    )

    create_bounds: BoolProperty(
        name="Create ODR Bounds",
        description="Create center and AABB helper objects from the ODR file",
        default=True
    )

    limit_material_name: BoolProperty(
        name="Limit Material Names to 20 Characters",
        description="Keeps material names under the older OpenIV-friendly length used by this importer",
        default=True
    )

    def execute(self, context):
        directory = os.path.dirname(self.filepath)
        selected_files = [file_elem.name for file_elem in self.files]

        if not selected_files:
            selected_files = [os.path.basename(self.filepath)]

        imported_count = 0

        for selected_file in selected_files:
            filepath = os.path.join(directory, selected_file)
            extension = os.path.splitext(selected_file)[1].lower()

            try:
                if extension == ".odr":
                    imported_count += self.import_odr(context, filepath)
                elif extension == ".mesh":
                    imported_count += self.import_mesh_with_matching_odr(context, filepath)
                else:
                    self.report({'WARNING'}, f"Skipped unsupported OpenIV openFormat file: {selected_file}")

            except Exception as error:
                self.report({'ERROR'}, f"Error importing {selected_file}: {error}")

        if imported_count == 0:
            return {'CANCELLED'}

        self.report({'INFO'}, f"Imported {imported_count} OpenIV openFormat mesh object(s).")
        return {'FINISHED'}

    def import_odr(self, context, odr_filepath):
        directory = os.path.dirname(odr_filepath)
        base_name = os.path.splitext(os.path.basename(odr_filepath))[0]
        odr_data = self.parse_odr_file(odr_filepath)
        collection = self.create_collection(context, f"{base_name}.odr")
        rig, skeleton = self.import_skeleton(context, collection, odr_filepath, odr_data)
        self.import_lights(collection, odr_filepath, odr_data)

        imported_count = 0
        lod_items = self.get_lod_items(odr_data)

        if not self.import_all_lods and lod_items:
            lod_items = lod_items[:1]

        if not lod_items:
            guessed_mesh = os.path.join(directory, f"{base_name}_high.mesh")
            if not os.path.exists(guessed_mesh):
                guessed_mesh = os.path.join(directory, f"{base_name}.mesh")
            lod_items = [("high", {"mesh_file": os.path.basename(guessed_mesh), "distance": None})]

        for lod_name, lod_data in lod_items:
            mesh_entries = lod_data.get('mesh_entries') or [
                {'mesh_file': name, 'bone_id': 0}
                for name in (lod_data.get('mesh_files') or [lod_data.get('mesh_file')])
            ]
            for entry in mesh_entries:
                mesh_file = entry['mesh_file']
                if not mesh_file:
                    continue
                mesh_filepath = os.path.join(directory, mesh_file)
                if not os.path.exists(mesh_filepath):
                    self.report({'WARNING'}, f"Missing {lod_name} mesh referenced by {os.path.basename(odr_filepath)}: {mesh_file}")
                    continue
                objects = self.import_mesh_file(context, mesh_filepath, collection, odr_data, lod_name, entry['bone_id'], rig, skeleton)
                imported_count += len(objects)

        if self.create_bounds:
            self.create_odr_helpers(collection, odr_data, base_name)

        return imported_count

    def import_lights(self, collection, odr_filepath, odr_data):
        collection['blendr_iv_odr'] = True
        filename = odr_data.get('light_file')
        if not filename:
            return
        filepath = os.path.normpath(os.path.join(os.path.dirname(odr_filepath), filename))
        if not os.path.isfile(filepath):
            message = 'Missing light file referenced by {}: {}'.format(os.path.basename(odr_filepath), filename)
            collection['blendr_iv_light_error'] = message
            self.report({'WARNING'}, message)
            return
        try:
            lights = parse_light_file(filepath)
        except (OSError, ValueError) as error:
            raise ValueError('Could not read light file {}: {}'.format(filename, error)) from error
        created = {'objects': [], 'lights': []}
        for index, light in enumerate(lights):
            create_light(collection, light.get('name', 'Light_{}'.format(index)), light, created)

    def import_mesh_with_matching_odr(self, context, mesh_filepath):
        directory = os.path.dirname(mesh_filepath)
        mesh_name = os.path.basename(mesh_filepath)
        base_mesh_name = os.path.splitext(mesh_name)[0]
        odr_filepath = self.find_matching_odr(directory, base_mesh_name, mesh_filepath)
        odr_data = self.parse_odr_file(odr_filepath) if odr_filepath else self.empty_odr_data()
        collection_name = os.path.basename(odr_filepath) if odr_filepath else f"{base_mesh_name}.mesh"
        collection = self.create_collection(context, collection_name)
        rig, skeleton = self.import_skeleton(context, collection, odr_filepath, odr_data)
        if odr_filepath:
            self.import_lights(collection, odr_filepath, odr_data)
        lod_name = self.get_lod_name_from_mesh_name(base_mesh_name)
        bone_id = 0
        if odr_filepath:
            base_directory = os.path.dirname(odr_filepath)
            requested = os.path.normcase(os.path.abspath(mesh_filepath))
            for level, lod_data in odr_data['lods'].items():
                for entry in lod_data.get('mesh_entries', []):
                    referenced = os.path.normcase(os.path.abspath(os.path.join(base_directory, entry['mesh_file'])))
                    if requested == referenced:
                        lod_name, bone_id = level, entry['bone_id']
                        break

        obj = self.import_mesh_file(context, mesh_filepath, collection, odr_data, lod_name, bone_id, rig, skeleton)

        if obj and self.create_bounds and odr_filepath:
            self.create_odr_helpers(collection, odr_data, os.path.splitext(os.path.basename(odr_filepath))[0])

        if odr_filepath:
            self.report({'INFO'}, f"Imported {mesh_name} with matching {os.path.basename(odr_filepath)} data applied.")
        else:
            self.report({'WARNING'}, f"Imported {mesh_name} but no matching .odr file found.")

        return len(obj) if obj else 0

    #######################################################
    def import_skeleton(self, context, collection, odr_filepath, odr_data):
        filename = odr_data.get('skeleton_file')
        if not filename or not odr_filepath:
            return None, None
        filepath = os.path.normpath(os.path.join(os.path.dirname(odr_filepath), filename))
        if not os.path.isfile(filepath):
            self.report({'WARNING'}, 'Missing skeleton referenced by {}: {}'.format(os.path.basename(odr_filepath), filename))
            return None, None
        # Keep the mesh skin attributes if the skeleton cannot be reconstructed.
        try:
            skeleton = parse_skeleton(filepath)
            rig = create_skeleton(context, collection, os.path.splitext(os.path.basename(filepath))[0], skeleton)
        except (OSError, ValueError, RuntimeError) as error:
            self.report({'WARNING'}, 'Could not import skeleton {}: {} Mesh skin data will be retained.'.format(filename, error))
            return None, None
        rig['blendr_source'] = filepath
        return rig, skeleton

    #######################################################
    def import_mesh_file(self, context, mesh_filepath, collection, odr_data, lod_name, bone_id=0, rig=None, skeleton=None):
        primitives = parse_mesh(mesh_filepath)
        mesh_name = os.path.splitext(os.path.basename(mesh_filepath))[0]
        objects = []
        for geometry_index, geometry in enumerate(primitives):
            name = mesh_name if len(primitives) == 1 else f"{mesh_name}_Geometry_{geometry_index}"
            mesh = bpy.data.meshes.new(name=name)
            mesh.from_pydata(geometry['vertices'], [], geometry['faces'])
            mesh.update()
            if len(mesh.polygons) != len(geometry['faces']):
                raise ValueError("Blender changed the source triangle count.")
            obj = bpy.data.objects.new(name=name, object_data=mesh)
            collection.objects.link(obj)
            obj['openiv_lod'] = lod_name
            obj['openiv_bone_id'] = bone_id
            obj['blendr_game'] = 'IV'
            obj['blendr_source_format'] = 'mesh'
            obj['blendr_source'] = mesh_filepath
            obj['blendr_lod'] = lod_name
            obj['blendr_source_vertex_count'] = len(geometry['vertices'])
            obj['blendr_source_triangle_count'] = len(geometry['faces'])
            obj['blendr_source_loop_count'] = len(mesh.loops)
            obj['blendr_material_index'] = geometry['material_index']
            obj['blendr_geometry_index'] = geometry_index
            lod_info = odr_data.get('lods', {}).get(lod_name)
            if lod_info and lod_info.get('distance') is not None:
                obj['openiv_lod_distance'] = lod_info['distance']
            create_semantic_attributes(mesh, geometry, geometry_index)
            create_source_attributes(mesh, geometry)
            if geometry.get('skin_counts'):
                write_int_attribute(mesh, 'blendr_skin_influence_count', 'POINT', geometry['skin_counts'])
                obj['blendr_has_skin_data'] = True
                if rig is not None:
                    attach_skin(obj, geometry, rig, skeleton)
            for layer_index, values in enumerate(geometry['uv_layers']):
                layer = mesh.uv_layers.new(name='UVMap' if layer_index == 0 else f'UVMap_{layer_index}')
                for loop in mesh.loops:
                    layer.data[loop.index].uv = values[loop.vertex_index]
            values = geometry['color_layers'][0]
            if hasattr(mesh, 'color_attributes'):
                color_layer = mesh.color_attributes.new(name='Color', type='FLOAT_COLOR', domain='POINT')
                for item, value in zip(color_layer.data, values):
                    item.color = value
            else:
                color_layer = mesh.vertex_colors.new(name='Color')
                for loop in mesh.loops:
                    color_layer.data[loop.index].color = values[loop.vertex_index]
            for polygon in mesh.polygons:
                polygon.use_smooth = True
            set_vertex_normals(mesh, geometry['normals'])
            shader_index = geometry['material_index']
            shaders = odr_data.get('shaders', [])
            shader_info = shaders[shader_index] if shader_index < len(shaders) else {}
            material_name = shader_info.get('material_name') or f'Material_{shader_index}'
            material_cache = odr_data.setdefault('material_cache', {})
            material = material_cache.get(shader_index)
            if material is None:
                material = bpy.data.materials.new(material_name)
                material['blendr_material_index'] = shader_index
                if self.apply_odr_materials and shader_info.get('shader_name'):
                    material['blendr_shader_name'] = shader_info['shader_name']
                    material['openiv_shader_line'] = shader_info.get('shader_line', shader_info['shader_name'])
                    material['openiv_shader_source_directory'] = shader_info.get('source_directory', '')
                    # Keep each DDS at its original position in the shader line.
                    for texture in shader_info.get('textures', []):
                        if not os.path.isfile(texture['path']):
                            continue
                        image = bpy.data.images.load(texture['path'], check_existing=True)
                        material.use_nodes = True
                        texture_node = material.node_tree.nodes.new('ShaderNodeTexImage')
                        texture_node.image = image
                        texture_node.label = 'OpenFormats texture {}'.format(texture['index'])
                        texture_node['openiv_texture_token_index'] = texture['index']
                        texture_node['openiv_texture_reference'] = texture['reference']
                        if texture['index'] == 1 and shader_info['shader_name'].lower() in ('gta_default.sps', 'gta_alpha.sps'):
                            texture_node['openiv_diffuse_texture'] = True
                            principled = material.node_tree.nodes.get('Principled BSDF')
                            if principled:
                                material.node_tree.links.new(texture_node.outputs['Color'], principled.inputs['Base Color'])
                material_cache[shader_index] = material
            mesh.materials.append(material)
            obj['blendr_source_material_name'] = material_name
            obj.select_set(True)
            context.view_layer.objects.active = obj
            objects.append(obj)
        return objects

    def mesh_has_material(self, mesh, material_name):
        return any(material and material.name == material_name for material in mesh.materials)

    def create_collection(self, context, collection_name):
        collection = bpy.data.collections.new(name=collection_name)
        context.scene.collection.children.link(collection)
        return collection

    def get_lod_items(self, odr_data):
        lods = odr_data.get("lods", {})
        items = []

        for lod_name in LOD_ORDER:
            lod_data = lods.get(lod_name)
            if lod_data:
                items.append((lod_name, lod_data))

        return items

    def find_matching_odr(self, directory, base_mesh_name, mesh_filepath=None):
        odr_base_name = base_mesh_name

        for suffix in LOD_SUFFIXES:
            if odr_base_name.endswith(suffix):
                odr_base_name = odr_base_name[: -len(suffix)]
                break

        odr_filepath = os.path.join(directory, f"{odr_base_name}.odr")
        if os.path.exists(odr_filepath):
            return odr_filepath

        # OpenFormats normally stores meshes in a directory beside the ODR.
        # Verify the descriptor references this file before pairing them.
        parent = os.path.dirname(directory)
        candidate = os.path.join(parent, os.path.basename(directory) + '.odr')
        if os.path.isfile(candidate):
            descriptor = self.parse_odr_file(candidate)
            requested = os.path.normcase(os.path.abspath(mesh_filepath or os.path.join(directory, base_mesh_name + '.mesh')))
            for lod_data in descriptor['lods'].values():
                for entry in lod_data.get('mesh_entries', []):
                    referenced = os.path.normcase(os.path.abspath(os.path.join(parent, entry['mesh_file'])))
                    if requested == referenced:
                        return candidate

        return None

    def get_lod_name_from_mesh_name(self, base_mesh_name):
        for lod_name in LOD_ORDER:
            if base_mesh_name.endswith(f"_{lod_name}"):
                return lod_name
        return "high"

    def ensure_valid_vertices(self, vertices):
        for index, vertex in enumerate(vertices):
            if len(vertex) != 3 or not all(math.isfinite(value) for value in vertex):
                raise ValueError(f"Invalid position at vertex {index}.")
        if not vertices:
            raise ValueError("The mesh contains no vertices.")
        return vertices

    def ensure_valid_faces(self, faces, vertex_count):
        for index, face in enumerate(faces):
            if len(face) != 3 or any(value < 0 or value >= vertex_count for value in face):
                raise ValueError(f"Triangle {index} refers to an invalid vertex.")
        if not faces:
            raise ValueError("The mesh contains no triangles.")
        return faces

    def parse_mesh_file(self, filepath):
        vertices = []
        faces = []
        materials = []
        reading_vertices = False
        reading_faces = False

        with open(filepath, 'r', encoding='utf-8', errors='ignore') as file:
            lines = file.readlines()

        if not lines or not lines[0].strip().startswith("Version"):
            raise ValueError("Unsupported .mesh file. Missing Version line.")

        for line in lines[1:]:
            stripped_line = line.strip()

            if not stripped_line:
                continue

            if stripped_line.startswith("Verts"):
                reading_vertices = True
                reading_faces = False
                continue

            if stripped_line.startswith("Idx"):
                reading_faces = True
                reading_vertices = False
                continue

            if stripped_line.startswith("Material"):
                material_name = self.read_mesh_material_name(stripped_line)
                if material_name:
                    materials.append(material_name)
                continue

            if stripped_line == "}":
                reading_vertices = False
                reading_faces = False
                continue

            if reading_vertices:
                vertex = self.read_mesh_vertex(stripped_line)
                if vertex:
                    vertices.append(vertex)
                continue

            if reading_faces:
                face = self.read_mesh_face(stripped_line)
                if face:
                    faces.append(face)

        return vertices, faces, materials

    def read_mesh_vertex(self, line):
        position_text = line.split('/', 1)[0].strip()
        parts = position_text.split()

        if len(parts) < 3:
            return None

        try:
            return (float(parts[0]), float(parts[1]), float(parts[2]))
        except ValueError:
            return None

    def read_mesh_face(self, line):
        face_indices = []

        for part in line.replace(',', ' ').split():
            try:
                face_indices.append(int(part))
            except ValueError:
                pass

        if len(face_indices) >= 3:
            return (face_indices[0], face_indices[1], face_indices[2])

        return None

    def read_mesh_material_name(self, line):
        parts = line.split()
        if len(parts) < 2:
            return None

        material_name = os.path.splitext(os.path.basename(parts[1].replace('\\', os.sep)))[0]
        return self.clean_material_name(material_name)

    def parse_odr_file(self, filepath):
        root = read_blocks(filepath)
        parts = root['header'].split()
        if len(parts) < 3 or parts[1] != '110':
            raise ValueError('Unsupported IV openFormats drawable version.')
        data = self.empty_odr_data()
        data['version'] = ' '.join(parts[1:])
        # Read the skeleton reference separately from the nested bone blocks.
        for group in walk_blocks(root, 'skel'):
            for line in group['items']:
                if isinstance(line, str):
                    reference = line.split()
                    if len(reference) == 2 and reference[0].lower() == 'skel':
                        data['skeleton_file'] = reference[1].replace('\\', os.sep)
        for group in walk_blocks(root, 'light'):
            for line in group['items']:
                if isinstance(line, str):
                    reference = line.split()
                    if len(reference) == 2 and reference[0].lower() == 'light':
                        data['light_file'] = reference[1].replace('\\', os.sep)
        for shaders in walk_blocks(root, 'Shaders'):
            for item in shaders['items']:
                line = item if isinstance(item, str) else item['header']
                tokens = line.split()
                if tokens and tokens[0].lower().endswith('.sps'):
                    data['shaders'].append({'shader_name': tokens[0],
                                            'material_name': tokens[1] if len(tokens) > 1 else os.path.splitext(os.path.basename(tokens[0]))[0],
                                            'shader_line': line, 'params': []})
        for shader in data['shaders']:
            tokens = shader['shader_line'].split()
            directory = os.path.dirname(filepath)
            shader['source_directory'] = directory
            shader['textures'] = [
                {'index': index, 'reference': token,
                 'path': os.path.normpath(os.path.join(directory, token.replace('\\', os.sep)))}
                for index, token in enumerate(tokens[1:], 1) if token.lower().endswith('.dds')
            ]
        for group in walk_blocks(root, 'lodgroup'):
            for line in group['items']:
                if not isinstance(line, str):
                    continue
                parts = line.split()
                if not parts:
                    continue
                if parts[0] in LOD_ORDER and len(parts) >= 3 and parts[1].lower() != 'none':
                    try:
                        count = int(parts[1])
                    except ValueError:
                        continue
                    if count > 0 and len(parts) >= 5:
                        if len(parts) != 3 + count * 2:
                            raise ValueError(f"Invalid {parts[0]} mesh reference count.")
                        entries = []
                        for index in range(count):
                            name = parts[2 + index * 2].replace('\\', os.sep)
                            try:
                                bone_id = int(parts[3 + index * 2])
                            except ValueError as error:
                                raise ValueError(f"Invalid {parts[0]} bone ID.") from error
                            entries.append({'mesh_file': name, 'bone_id': bone_id})
                        files = [entry['mesh_file'] for entry in entries]
                        data['lods'][parts[0]] = {'mesh_file': files[0], 'mesh_files': files,
                                                   'mesh_entries': entries, 'distance': self.to_float(parts[-1])}
                elif parts[0] == 'center':
                    data['center'] = self.read_vector_line(line)
                elif parts[0] in ('AABBMin', 'AABBMax'):
                    data['bounding_box']['min' if parts[0] == 'AABBMin' else 'max'] = self.read_vector_line(line)
                elif parts[0] == 'radius' and len(parts) > 1:
                    data['radius'] = self.to_float(parts[1])
        return data

    def empty_odr_data(self):
        return {
            "version": None,
            "skeleton_file": None,
            "light_file": None,
            "shaders": [],
            "lods": {},
            "bounding_box": {},
            "center": None,
            "radius": None
        }

    def read_odr_shader(self, line):
        parts = line.split()
        if len(parts) < 2:
            return None

        shader_name = parts[0]
        full_material_path = parts[1]
        material_name = os.path.splitext(os.path.basename(full_material_path.replace('\\', os.sep)))[0]
        params = [self.to_float(part, part) for part in parts[2:]]

        return {
            "shader_name": shader_name,
            "material_name": self.clean_material_name(material_name),
            "params": params
        }

    def read_odr_lod(self, line):
        parts = line.split()
        if len(parts) < 2 or parts[0] not in LOD_ORDER:
            return None

        lod_name = parts[0]
        mesh_file = parts[1]
        distance = self.to_float(parts[2]) if len(parts) > 2 else None
        return lod_name, {"mesh_file": mesh_file, "distance": distance}

    def read_vector_line(self, line):
        parts = line.split()[1:4]
        if len(parts) != 3:
            return None
        return tuple(self.to_float(part, 0.0) for part in parts)

    def apply_odr_data_to_mesh(self, mesh_obj, data):
        for shader_info in data.get("shaders", []):
            material = self.create_material(shader_info)
            if not self.mesh_has_material(mesh_obj.data, material.name):
                mesh_obj.data.materials.append(material)

        if data.get("radius") is not None:
            mesh_obj["openiv_radius"] = data["radius"]

    def create_odr_helpers(self, collection, data, base_name):
        center = data.get("center")
        bounds = data.get("bounding_box", {})
        min_coords = bounds.get("min")
        max_coords = bounds.get("max")

        if center:
            center_empty = bpy.data.objects.new(f"{base_name}_center", None)
            center_empty.empty_display_type = 'SPHERE'
            center_empty.empty_display_size = 0.25
            center_empty.location = center
            collection.objects.link(center_empty)

        if min_coords and max_coords:
            box_mesh = self.create_aabb_mesh(f"{base_name}_aabb_mesh", min_coords, max_coords)
            box_obj = bpy.data.objects.new(f"{base_name}_aabb", box_mesh)
            box_obj.display_type = 'WIRE'
            collection.objects.link(box_obj)

    def create_aabb_mesh(self, mesh_name, min_coords, max_coords):
        min_x, min_y, min_z = min_coords
        max_x, max_y, max_z = max_coords
        vertices = [
            (min_x, min_y, min_z),
            (min_x, min_y, max_z),
            (min_x, max_y, min_z),
            (min_x, max_y, max_z),
            (max_x, min_y, min_z),
            (max_x, min_y, max_z),
            (max_x, max_y, min_z),
            (max_x, max_y, max_z),
        ]
        edges = [
            (0, 1), (0, 2), (0, 4),
            (3, 1), (3, 2), (3, 7),
            (5, 1), (5, 4), (5, 7),
            (6, 2), (6, 4), (6, 7),
        ]
        mesh = bpy.data.meshes.new(mesh_name)
        mesh.from_pydata(vertices, edges, [])
        mesh.update()
        return mesh

    def create_material(self, shader_info):
        material_name = shader_info.get("material_name") or "default_material"
        material = self.get_or_create_material(material_name)
        material.use_nodes = True

        nodes = material.node_tree.nodes
        nodes.clear()

        shader = nodes.new(type="ShaderNodeBsdfPrincipled")
        params = shader_info.get("params", [])
        roughness = params[0] if len(params) > 0 and isinstance(params[0], float) else 1.0
        metallic = params[1] if len(params) > 1 and isinstance(params[1], float) else 0.0

        if "Roughness" in shader.inputs:
            shader.inputs["Roughness"].default_value = roughness
        if "Metallic" in shader.inputs:
            shader.inputs["Metallic"].default_value = metallic

        material_output = nodes.new(type="ShaderNodeOutputMaterial")
        material.node_tree.links.new(shader.outputs["BSDF"], material_output.inputs["Surface"])
        return material

    def get_or_create_material(self, material_name):
        material_name = self.clean_material_name(material_name)
        material = bpy.data.materials.get(material_name)
        if material is None:
            material = bpy.data.materials.new(name=material_name)
        return material

    def clean_material_name(self, material_name):
        if not material_name:
            material_name = "default_material"
        if self.limit_material_name:
            material_name = material_name[:20]
        return material_name

    def to_float(self, value, fallback=None):
        try:
            return float(value)
        except (TypeError, ValueError):
            return fallback



ImportMeshWithODR = ImportOpenIVFormats


def menu_func_import(self, context):
    self.layout.operator(ImportOpenIVFormats.bl_idname, text="OpenIV openFormats (.odr/.mesh)")


def register():
    bpy.utils.register_class(ImportOpenIVFormats)


def unregister():
    bpy.utils.unregister_class(ImportOpenIVFormats)


if __name__ == "__main__":
    register()
