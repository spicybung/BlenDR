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

import bpy
from bpy.props import BoolProperty, CollectionProperty, EnumProperty, IntProperty, StringProperty
from bpy.types import Operator, OperatorFileListElement
from bpy_extras.io_utils import ImportHelper

from ...RELib.IV.textures import read_texture_files
from .texture_images import import_texture_images


#######################################################
class IMPORT_OT_wtd_textures(Operator, ImportHelper):
    """Load and pack IV textures, preserving their original names and mip data"""
    bl_idname = 'import_scene.iv_wtd'
    bl_label = 'Import RAGE IV Textures'
    bl_options = {'REGISTER', 'UNDO'}
    filename_ext = '.wtd'

    filter_glob: StringProperty(default='*.wtd;*.rsc;*.img', options={'HIDDEN'})
    files: CollectionProperty(type=OperatorFileListElement, options={'HIDDEN', 'SKIP_SAVE'})
    directory: StringProperty(subtype='DIR_PATH', options={'HIDDEN', 'SKIP_SAVE'})
    name_filter: StringProperty(name='Texture Name', description='Leave blank to load every texture', default='')
    max_textures: IntProperty(name='Texture Limit', description='Use zero to load every matching texture', default=0, min=0, max=10000)
    color_space: EnumProperty(name='Interpretation', items=(('sRGB', 'Color', 'Use these images as color textures'), ('Non-Color', 'Data', 'Keep channel values for normals, masks and other data')), default='sRGB')
    attach_materials: BoolProperty(name='Connect Matching Textures', description='Connect textures to materials when their names match', default=True)

    def draw(self, context):
        self.layout.prop(self, 'name_filter')
        self.layout.prop(self, 'max_textures')
        self.layout.prop(self, 'color_space')
        self.layout.prop(self, 'attach_materials')

    def execute(self, context):
        try:
            folder = Path(self.directory) if self.directory else Path(self.filepath).parent
            sources = [folder / file.name for file in self.files] if self.files else [Path(self.filepath)]
            textures, report = read_texture_files(sources, name_filter=self.name_filter, max_textures=self.max_textures)
            if not textures:
                if report['errors'] or report['warnings']:
                    text = bpy.data.texts.new(name='BlenDR IV texture report')
                    text.write(json.dumps(report, indent=2, ensure_ascii=False) + '\n')
                    self.report({'WARNING'}, 'No textures loaded; see the IV texture report.')
                else:
                    self.report({'WARNING'}, 'No supported textures matched this selection.')
                return {'CANCELLED'}
            images, matches = import_texture_images(textures, color_space=self.color_space, attach_materials=self.attach_materials)
            report['material_nodes'] = matches
            text = bpy.data.texts.new(name='BlenDR IV texture report')
            text.write(json.dumps(report, indent=2, ensure_ascii=False) + '\n')
        except Exception as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        level = {'WARNING'} if report['errors'] or matches['ambiguous'] else {'INFO'}
        self.report(level, f"Imported {len(images)} textures and connected {matches['matched_nodes']} material images")
        return {'FINISHED'}


#######################################################
def register():
    bpy.utils.register_class(IMPORT_OT_wtd_textures)


#######################################################
def unregister():
    bpy.utils.unregister_class(IMPORT_OT_wtd_textures)
