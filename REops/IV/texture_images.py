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

import hashlib
import json
from pathlib import Path
import re
import tempfile

import bpy

from ...RELib.IV.wtd import make_dds, read_texture


#######################################################
def get_texture_image_index():
    names = {}
    for image in bpy.data.images:
        if image.get('blendr_game') != 'IV' or not image.get('blendr_texture_name'):
            continue
        name = image['blendr_texture_name'].casefold()
        digest = image.get('blendr_dds_sha256', image.name)
        names.setdefault(name, {}).setdefault(digest, image)
    return names


#######################################################
def assign_texture_node(node, image, changed_nodes):
    keys = ('blendr_auto_image_name', 'blendr_auto_image_digest')
    if changed_nodes is not None:
        changed_nodes.append((node, node.image, {key: node.get(key) for key in keys}))
    node.image = image
    if image is None:
        for key in keys:
            if key in node:
                del node[key]
    else:
        node['blendr_auto_image_name'] = image.name
        node['blendr_auto_image_digest'] = image.get('blendr_dds_sha256', '')


#######################################################
def add_material_texture_nodes(material, description, image_index, created_nodes=None, changed_nodes=None):
    result = {'matched': 0, 'missing': [], 'ambiguous': []}
    if not material.use_nodes:
        return result
    for reference in description.get('texture_references', []):
        texture_name = reference['texture_name']
        parameter_index = reference['parameter_index']
        candidates = image_index.get(texture_name.casefold(), {})
        embedded_digest = reference.get('embedded_dds_sha256')
        if reference.get('embedded') and embedded_digest:
            matches = [image for digest, image in candidates.items() if digest == embedded_digest]
        else:
            matches = list(candidates.values())
        nodes = [node for node in material.node_tree.nodes if node.type == 'TEX_IMAGE' and node.get('blendr_parameter_index') == parameter_index and node.get('blendr_texture_name') == texture_name]
        if len(nodes) > 1:
            result['ambiguous'].append(texture_name)
            continue
        if nodes:
            node = nodes[0]
        else:
            node = material.node_tree.nodes.new(type='ShaderNodeTexImage')
            if created_nodes is not None:
                created_nodes.append((material, node))
            node.name = f"BlenDR Texture {parameter_index}"
            node.label = f"{texture_name} [{reference.get('parameter_hash_hex', '')}]"
            node.location = (-620, -240 * parameter_index)
            node['blendr_parameter_index'] = parameter_index
            node['blendr_texture_name'] = texture_name
            node['blendr_parameter_hash'] = reference.get('parameter_hash_hex', '')
            node['blendr_match_basis'] = 'embedded_pixels' if embedded_digest else 'name_only'
        automatic = node.image is not None and node.image.name == node.get('blendr_auto_image_name') and node.image.get('blendr_dds_sha256', '') == node.get('blendr_auto_image_digest')
        if len(matches) == 1:
            if node.image is None or automatic:
                assign_texture_node(node, matches[0], changed_nodes)
                result['matched'] += 1
        elif len(matches) > 1:
            if automatic:
                assign_texture_node(node, None, changed_nodes)
            result['ambiguous'].append(texture_name)
        else:
            if automatic:
                assign_texture_node(node, None, changed_nodes)
            result['missing'].append(texture_name)
    return result


#######################################################
def load_texture_images(textures, created_images, color_space='sRGB'):
    images = []
    with tempfile.TemporaryDirectory(prefix='blendr_wtd_') as temporary:
        folder = Path(temporary)
        for index, texture in enumerate(textures):
            dds = make_dds(texture)
            path = folder / f"texture_{index:05d}.dds"
            path.write_bytes(dds)
            image = bpy.data.images.load(str(path), check_existing=False)
            created_images.append(image)
            alpha_preview = False
            if texture['format_code'] == 28 and not image.has_data:
                # Older Blender versions cannot read an alpha-only DDS.
                bpy.data.images.remove(image)
                created_images.pop()
                alpha = texture['data']
                pixels = bytearray(b'\xff' * (len(alpha) * 4))
                pixels[3::4] = alpha
                preview = dict(texture, format_code=21, data=pixels)
                path.write_bytes(make_dds(preview))
                image = bpy.data.images.load(str(path), check_existing=False)
                created_images.append(image)
                alpha_preview = True
            if tuple(image.size) != (texture['width'], texture['height']):
                raise ValueError(f"Blender did not read the expected size for {texture['name']}.")
            if not image.has_data:
                raise ValueError(f"Blender could not decode {texture['name']}.")
            image.name = texture['name']
            image.colorspace_settings.name = color_space
            image.alpha_mode = 'STRAIGHT'
            image.pack()
            if image.packed_file is None:
                raise ValueError(f"Blender could not pack {texture['name']}.")
            safe_name = re.sub(r'[^A-Za-z0-9_.-]', '_', texture['name']) or f"texture_{index:05d}"
            image.filepath = '//' + safe_name + '.dds'
            image.use_fake_user = True
            image['blendr_game'] = 'IV'
            image['blendr_texture_name'] = texture['name']
            image['blendr_texture_hash'] = texture.get('hash_hex', '')
            image['blendr_source'] = str(texture.get('source_path', texture.get('source_name', '')))
            image['blendr_source_name'] = texture.get('source_name', texture['name'])
            image['blendr_system_offset'] = int(texture['system_offset'])
            image['blendr_data_offset'] = int(texture['data_offset'])
            image['blendr_format'] = str(texture['format'])
            image['blendr_mip_count'] = int(texture['mip_count'])
            image['blendr_dds_sha256'] = hashlib.sha256(dds).hexdigest()
            if alpha_preview:
                image['blendr_alpha_preview'] = True
            if texture.get('archive_offset') is not None:
                image['blendr_archive_offset'] = int(texture['archive_offset'])
            images.append(image)
    return images


#######################################################
def load_embedded_images(drawables, created_images):
    textures = []
    seen = set()
    warnings = []
    for drawable in drawables:
        resource = drawable.get('resource')
        if resource is None:
            continue
        for material in drawable.get('materials', []):
            for reference in material.get('texture_references', []):
                if not reference.get('embedded'):
                    continue
                key = (id(resource), reference['texture_offset'])
                try:
                    texture = read_texture(resource, reference['texture_offset'])
                    reference['embedded_dds_sha256'] = hashlib.sha256(make_dds(texture)).hexdigest()
                    if key in seen:
                        continue
                    seen.add(key)
                    texture['source_path'] = drawable.get('archive_path', drawable.get('source_path', ''))
                    if drawable.get('archive_offset') is not None:
                        texture['archive_offset'] = drawable['archive_offset']
                    textures.append(texture)
                except ValueError as error:
                    message = f"{drawable['name']}: embedded texture {reference['texture_name']} was not loaded: {error}"
                    drawable.setdefault('warnings', []).append(message)
                    warnings.append(message)
    images = load_texture_images(textures, created_images)
    return {'image_count': len(images), 'warnings': warnings}


#######################################################
def attach_loaded_images(created_nodes, changed_nodes):
    image_index = get_texture_image_index()
    result = {'matched_nodes': 0, 'missing': [], 'ambiguous': []}
    for material in bpy.data.materials:
        if material.get('blendr_game') != 'IV' or not material.get('blendr_source_material'):
            continue
        description = json.loads(material['blendr_source_material'])
        matches = add_material_texture_nodes(material, description, image_index, created_nodes, changed_nodes)
        result['matched_nodes'] += matches['matched']
        result['missing'].extend(matches['missing'])
        result['ambiguous'].extend(matches['ambiguous'])
    result['missing'] = sorted(set(result['missing']))
    result['ambiguous'] = sorted(set(result['ambiguous']))
    return result


#######################################################
def import_texture_images(textures, color_space='sRGB', attach_materials=True):
    created_images = []
    created_nodes = []
    changed_nodes = []
    try:
        images = load_texture_images(textures, created_images, color_space=color_space)
        matches = attach_loaded_images(created_nodes, changed_nodes) if attach_materials else {'matched_nodes': 0, 'missing': [], 'ambiguous': []}
    except Exception:
        for node, old_image, old_properties in reversed(changed_nodes):
            node.image = old_image
            for key, value in old_properties.items():
                if value is None:
                    if key in node:
                        del node[key]
                else:
                    node[key] = value
        for material, node in reversed(created_nodes):
            material.node_tree.nodes.remove(node)
        for image in reversed(created_images):
            bpy.data.images.remove(image, do_unlink=True)
        raise
    return images, matches
