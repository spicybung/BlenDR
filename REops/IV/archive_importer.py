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

import bpy
from bpy.props import BoolProperty, EnumProperty, IntProperty, StringProperty
from bpy.types import Operator
from bpy_extras.io_utils import ImportHelper

from ...RELib.IV.imports import read_archive_models, read_model_file
from .scene import LOD_ITEMS, import_drawables


#######################################################
class IMPORT_OT_img_models(Operator, ImportHelper):
    """Import supported drawable resources directly from an IV IMG"""
    bl_idname = "import_scene.iv_img"
    bl_label = "Import RAGE IV Models from IMG"
    bl_options = {'REGISTER', 'UNDO'}
    filename_ext = ".img"

    filter_glob: StringProperty(default="*.img", options={'HIDDEN'})
    name_filter: StringProperty(name="Model Name", description="Leave blank to import any available model", default='')
    max_models: IntProperty(name="Model Limit", description="Use zero to import every matching model", default=20, min=0, max=10000)
    lod: EnumProperty(name="Detail Level", items=LOD_ITEMS, default='0')
    flip_v: BoolProperty(name="Flip UV V", default=False)

    def draw(self, context):
        self.layout.prop(self, 'name_filter')
        self.layout.prop(self, 'max_models')
        self.layout.prop(self, 'lod')
        self.layout.prop(self, 'flip_v')

    def execute(self, context):
        try:
            drawables, report = read_archive_models(self.filepath, name_filter=self.name_filter, max_models=self.max_models, lod=int(self.lod))
            if not drawables:
                if report['resource_count'] == 0:
                    self.report({'WARNING'}, "No readable model resources were found in this IMG.")
                else:
                    self.report({'WARNING'}, "No models matched this name and detail level. Check the console for the archive report.")
                print(report)
                return {'CANCELLED'}
            result = import_drawables(context, drawables, title=os.path.basename(self.filepath), report=report, flip_v=self.flip_v)
        except Exception as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        level = {'WARNING'} if report['failed_entries'] or result.get('skeleton_warnings') else {'INFO'}
        self.report(level, f"Imported {result['model_count']} models ({result['geometry_count']} geometries). Details are in the BlenDR IV import report.")
        return {'FINISHED'}


#######################################################
class IMPORT_OT_wft_reader(Operator, ImportHelper):
    """Import the main static drawable in an IV vehicle or fragment"""
    bl_idname = "import_scene.iv_wft"
    bl_label = "Import RAGE IV Vehicle / Fragment"
    bl_options = {'REGISTER', 'UNDO'}
    filename_ext = ".wft"

    filter_glob: StringProperty(default="*.wft", options={'HIDDEN'})
    lod: EnumProperty(name="Detail Level", items=LOD_ITEMS, default='0')
    flip_v: BoolProperty(name="Flip UV V", default=False)

    def draw(self, context):
        self.layout.prop(self, 'lod')
        self.layout.prop(self, 'flip_v')
        self.layout.label(text="Imports the main static drawable.")

    def execute(self, context):
        try:
            drawables = read_model_file(self.filepath, lod=int(self.lod))
            result = import_drawables(context, drawables, flip_v=self.flip_v)
        except Exception as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        if result.get('skeleton_warnings'):
            self.report({'WARNING'}, 'Geometry imported, but the skeleton was not reconstructed: ' + result['skeleton_warnings'][0])
        else:
            self.report({'INFO'}, f"Imported the main drawable ({result['geometry_count']} geometries)")
        return {'FINISHED'}


classes = (IMPORT_OT_img_models, IMPORT_OT_wft_reader)


#######################################################
def register():
    for cls in classes:
        bpy.utils.register_class(cls)


#######################################################
def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
