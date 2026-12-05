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
from pathlib import Path
import re
import tempfile

import bpy
from bpy.props import BoolProperty, CollectionProperty, EnumProperty, IntProperty, StringProperty
from bpy.types import Operator, OperatorFileListElement
from bpy_extras.io_utils import ImportHelper

from ...RELib.RDR2.resource import read_resource
from ...RELib.RDR2.texture import make_dds, read_dictionary


#######################################################
# Pack each readable texture into the blend file.
#######################################################
def import_images(textures, color_space='sRGB'):
    images = []
    errors = []
    with tempfile.TemporaryDirectory(prefix='blendr_rdr2_ytd_') as directory:
        for texture in textures:
            for slice_index in range(texture['depth']):
                image = None
                try:
                    path = Path(directory) / 'texture.dds'
                    path.write_bytes(make_dds(texture, slice_index))
                    image = bpy.data.images.load(str(path), check_existing=False)
                    if tuple(image.size) != (texture['width'], texture['height']) or not image.has_data:
                        raise ValueError('Blender cannot decode this DDS format.')
                    suffix = '' if texture['depth'] == 1 else '_{:03d}'.format(slice_index)
                    image.name = texture['name'] + suffix
                    image.colorspace_settings.name = color_space
                    image.alpha_mode = 'STRAIGHT'
                    image.pack()
                    if image.packed_file is None:
                        raise ValueError('Blender could not pack this image.')
                    safe_name = re.sub(r'[^A-Za-z0-9_.-]', '_', image.name) or 'texture'
                    image.filepath = '//' + safe_name + '.dds'
                    image.use_fake_user = True
                    image['blendr_game'] = 'RDR2'
                    image['blendr_texture_name'] = texture['name']
                    image['blendr_source'] = str(texture['source_path'])
                    image['blendr_texture_index'] = texture['index']
                    image['blendr_texture_format'] = texture['format_code']
                    image['blendr_texture_dimension'] = texture['dimension']
                    image['blendr_texture_slice'] = slice_index
                    image['blendr_texture_slices'] = texture['depth']
                    image['blendr_texture_usage'] = texture['usage']
                    image['blendr_mip_count'] = texture['mip_count']
                    images.append(image)
                except Exception as error:
                    if image is not None:
                        bpy.data.images.remove(image, do_unlink=True)
                    errors.append('{} slice {}: {}'.format(texture['name'], slice_index, error))
    return images, errors


#######################################################
def attach_images():
    names = {}
    for image in bpy.data.images:
        if image.get('blendr_game') == 'RDR2' and image.get('blendr_texture_name') and image.get('blendr_texture_slices', 1) == 1:
            names.setdefault(image['blendr_texture_name'].casefold(), []).append(image)
    matched = 0
    for material in bpy.data.materials:
        if material.get('blendr_game') != 'RDR2' or not material.use_nodes or material.node_tree is None:
            continue
        for node in material.node_tree.nodes:
            if node.type != 'TEX_IMAGE' or node.image is not None:
                continue
            name = node.get('blendr_texture_name', '')
            candidates = names.get(name.casefold(), [])
            if len(candidates) == 1:
                node.image = candidates[0]
                matched += 1
    return matched


#######################################################
class IMPORT_OT_rdr2_ytd(Operator, ImportHelper):
    """Import RDR2 texture dictionaries and pack readable images"""
    bl_idname = 'import_scene.blendr_rdr2_ytd'
    bl_label = 'Import Red Dead Redemption 2 Textures'
    bl_options = {'REGISTER', 'UNDO'}
    filename_ext = '.ytd'

    filter_glob: StringProperty(default='*.ytd;*.rsc', options={'HIDDEN'})
    files: CollectionProperty(type=OperatorFileListElement, options={'HIDDEN', 'SKIP_SAVE'})
    directory: StringProperty(subtype='DIR_PATH', options={'HIDDEN', 'SKIP_SAVE'})
    name_filter: StringProperty(name='Texture Name', default='', description='Leave blank to import all supported textures')
    max_textures: IntProperty(name='Texture Limit', default=0, min=0, max=4096, description='Use zero to import all matching textures')
    color_space: EnumProperty(name='Texture Type', items=(('sRGB', 'Color', 'Treat images as color textures'), ('Non-Color', 'Data', 'Keep channel values for normal and mask textures')), default='sRGB')
    allow_decrypted: BoolProperty(name='Already Decrypted', default=False, description='Use only when this extracted resource has already been decrypted')
    attach_materials: BoolProperty(name='Connect Matching Textures', default=True, description='Connect textures to materials when their names match')

    def draw(self, context):
        self.layout.prop(self, 'name_filter')
        self.layout.prop(self, 'max_textures')
        self.layout.prop(self, 'color_space')
        self.layout.prop(self, 'attach_materials')
        self.layout.prop(self, 'allow_decrypted')

    def execute(self, context):
        folder = Path(self.directory) if self.directory else Path(self.filepath).parent
        sources = [folder / item.name for item in self.files] if self.files else [Path(self.filepath)]
        textures = []
        errors = []
        for source in sources:
            try:
                resource = read_resource(str(source), allow_decrypted=self.allow_decrypted)
                loaded, warnings = read_dictionary(resource)
                errors.extend('{}: {}'.format(source.name, message) for message in warnings)
                for texture in loaded:
                    if self.name_filter.casefold() in texture['name'].casefold():
                        textures.append(texture)
                        if self.max_textures and len(textures) >= self.max_textures:
                            break
            except (OSError, ValueError) as error:
                errors.append('{}: {}'.format(source.name, error))
            if self.max_textures and len(textures) >= self.max_textures:
                break
        images, warnings = import_images(textures, color_space=self.color_space)
        errors.extend(warnings)
        if errors:
            report = bpy.data.texts.new(name='BlenDR RDR2 texture report')
            report.write(json.dumps({'errors': errors}, indent=2, ensure_ascii=False) + '\n')
        if not images:
            self.report({'ERROR'}, errors[0] if errors else 'No matching textures were found.')
            return {'CANCELLED'}
        if self.attach_materials:
            attach_images()
        self.report({'WARNING'} if errors else {'INFO'},
                    'Imported {} images{}'.format(len(images), '; see BlenDR RDR2 texture report' if errors else ''))
        return {'FINISHED'}


#######################################################
def register():
    bpy.utils.register_class(IMPORT_OT_rdr2_ytd)


#######################################################
def unregister():
    bpy.utils.unregister_class(IMPORT_OT_rdr2_ytd)
